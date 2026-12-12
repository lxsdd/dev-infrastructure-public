"""Read-only private R6 intake and owner-only draft receipt. Never executes archive code."""
import hashlib
import io
import json
import os
import pathlib
import re
import stat
import struct
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile

OWNER = "lxsdd"
VAULT = "lxsdd/foo_smart_tempo"
# Only this separately authorized private internal reference tag is eligible.
INTERNAL_REFERENCE_TAG = "internal-reference-smart-tempo-2.1.0-r6-20261212"
DEST = "lxsdd/dev-infrastructure-public"
BRANCH = "refs/heads/qa/smart-tempo-210-r6-reference"
HEX = re.compile(r"[0-9a-f]{64}")
FIELDS = {"release_id", "asset_id", "asset_name", "size", "sha256", "package_name",
          "package_sha256", "win32_sha256", "x64_sha256", "r6_name", "r6_size"}
MAX_BYTES = 64 * 1024 * 1024

class Refusal(Exception):
    pass

# Only these fixed labels may be emitted. Never emit response text, paths,
# arbitrary exception messages, the token, spec, private identifiers or bytes.
_STAGE = "INITIAL"
_STAGE_NAMES = frozenset({
    "INITIAL", "CONTEXT", "SPEC", "TOKEN_SETUP", "RETURN_ACL",
    "VAULT_ACL", "VAULT_REPO_METADATA", "VAULT_COLLABORATOR_LIST",
    "VAULT_OWNER_PERMISSION", "VAULT_INTERNAL_REFERENCE_METADATA", "VAULT_INTERNAL_TAG",
    "VAULT_ANONYMOUS_DENIAL",
    "VAULT_DOWNLOAD", "ARCHIVE_IDENTITY", "VAULT_RECHECK",
    "RETURN_DRAFT_TRANSFER", "TEMP_CLEANUP", "COMPLETE"
})
_REASON_NAMES = frozenset({
    "CONTEXT", "TOKEN_MISSING", "DUPLICATE_SPEC_FIELD", "SPEC_FIELDS",
    "SPEC_NUMBER", "SPEC_SIZE", "SPEC_DIGEST", "SPEC_NAME", "SPEC_TYPE",
    "GITHUB_REQUEST", "GITHUB_HTTP_401", "GITHUB_HTTP_403", "GITHUB_HTTP_404",
    "GITHUB_HTTP_429", "GITHUB_HTTP_500", "GITHUB_HTTP_502", "GITHUB_HTTP_503",
    "PAGINATION", "REPO_IDENTITY", "ACL_SHAPE",
    "ADDITIONAL_PRINCIPAL", "OWNER_PERMISSION", "VAULT_INTERNAL_REFERENCE",
    "VAULT_INTERNAL_TAG", "VAULT_ASSET",
    "ANONYMOUS_ENDPOINT", "BROWSER_ENDPOINT", "ANONYMOUS_ACCESS",
    "ANONYMOUS_NOT_DENIED", "OUTER_IDENTITY", "ZIP_SIZE", "ZIP_INVENTORY",
    "ZIP_PATH", "ZIP_DUPLICATE", "ZIP_SPECIAL", "ZIP_EXPANSION", "ZIP_CRC",
    "ZIP_MEMBER", "COMPONENT_IDENTITY", "R6_SIZE", "PE_HEADER", "PE_SIGNATURE",
    "ORIGINAL_DLL_IDENTITY", "RETURN_ALREADY_EXISTS", "RETURN_TAG_EXISTS",
    "RETURN_DRAFT_ADMISSION", "RETURN_UPLOAD_ENDPOINT", "RETURN_ASSET",
    "RETURN_BYTE_READBACK", "RETURN_PUBLIC_TAG", "RETURN_CLEANUP",
    "SELFTEST", "MODE"
})

def stage(name):
    global _STAGE
    require(name in _STAGE_NAMES, "CONTEXT")
    _STAGE = name

def safe_failure(exc):
    if isinstance(exc, Refusal) and len(exc.args) == 1 and isinstance(exc.args[0], str):
        reason = exc.args[0] if exc.args[0] in _REASON_NAMES else "UNCLASSIFIED_REFUSAL"
    elif isinstance(exc, json.JSONDecodeError):
        reason = "INVALID_JSON"
    elif isinstance(exc, zipfile.BadZipFile):
        reason = "INVALID_ZIP"
    elif isinstance(exc, subprocess.TimeoutExpired):
        reason = "SUBPROCESS_TIMEOUT"
    elif isinstance(exc, (KeyError, TypeError, IndexError, AttributeError)):
        reason = "RESPONSE_SHAPE"
    elif isinstance(exc, (OSError, urllib.error.URLError)):
        reason = "IO_FAILURE"
    else:
        reason = "UNCLASSIFIED_ERROR"
    return "R6_REFERENCE_TRANSPORT=REFUSED STAGE=" + _STAGE + " REASON=" + reason

def require(condition, code):
    if not condition:
        raise Refusal(code)

def digest(data):
    return hashlib.sha256(data).hexdigest()

def unique_object(items):
    result = {}
    for key, value in items:
        require(key not in result, "DUPLICATE_SPEC_FIELD")
        result[key] = value
    return result

def spec_parse(raw):
    s = json.loads(raw, object_pairs_hook=unique_object)
    require(isinstance(s, dict) and set(s) == FIELDS, "SPEC_FIELDS")
    for k in ("release_id", "asset_id", "size", "r6_size"):
        require(type(s[k]) is int and s[k] > 0, "SPEC_NUMBER")
    require(s["size"] <= MAX_BYTES and s["r6_size"] <= MAX_BYTES, "SPEC_SIZE")
    for k in ("sha256", "package_sha256", "win32_sha256", "x64_sha256"):
        require(isinstance(s[k], str) and HEX.fullmatch(s[k]), "SPEC_DIGEST")
    for k in ("asset_name", "package_name", "r6_name"):
        require(isinstance(s[k], str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", s[k]), "SPEC_NAME")
    require(s["asset_name"].endswith(".zip") and s["r6_name"].endswith(".zip")
            and s["package_name"].endswith(".fb2k-component"), "SPEC_TYPE")
    return s

def admit_context(e):
    require(e.get("GITHUB_REPOSITORY") == DEST and e.get("GITHUB_REF") == BRANCH
            and e.get("GITHUB_EVENT_NAME") == "push" and e.get("GITHUB_ACTOR") == OWNER
            and e.get("GITHUB_TRIGGERING_ACTOR") == OWNER and e.get("GITHUB_RUN_ATTEMPT") == "1"
            and re.fullmatch(r"[0-9]+", e.get("GITHUB_RUN_ID", ""))
            and re.fullmatch(r"[0-9a-f]{40}", e.get("GITHUB_SHA", "")), "CONTEXT")

def safe_zip(data):
    require(len(data) <= MAX_BYTES, "ZIP_SIZE")
    z = zipfile.ZipFile(io.BytesIO(data))
    seen = set()
    total = 0
    try:
        require(0 < len(z.infolist()) <= 10000, "ZIP_INVENTORY")
        for i in z.infolist():
            name = i.filename.rstrip("/")
            parts = name.split("/")
            require(name and "\\" not in name and ":" not in name and
                    all(p not in ("", ".", "..") and not p.endswith((" ", ".")) for p in parts),
                    "ZIP_PATH")
            require(name.casefold() not in seen, "ZIP_DUPLICATE")
            seen.add(name.casefold())
            mode = (i.external_attr >> 16) & 0xFFFF
            require(not stat.S_ISLNK(mode) and not (i.flag_bits & 1), "ZIP_SPECIAL")
            total += i.file_size
            require(total <= MAX_BYTES, "ZIP_EXPANSION")
        require(z.testzip() is None, "ZIP_CRC")
        return z
    except Exception:
        z.close()
        raise

def unique_member(z, basename):
    matches = [i for i in z.infolist() if not i.is_dir()
               and pathlib.PurePosixPath(i.filename).name == basename]
    require(len(matches) == 1, "ZIP_MEMBER")
    return z.read(matches[0])

def pe_machine(data):
    require(len(data) >= 64 and data[:2] == b"MZ", "PE_HEADER")
    pos = struct.unpack_from("<I", data, 60)[0]
    require(pos <= len(data) - 6 and data[pos:pos+4] == b"PE\0\0", "PE_SIGNATURE")
    return struct.unpack_from("<H", data, pos+4)[0]

def inspect_reference(data, s):
    require(len(data) == s["size"] and digest(data) == s["sha256"], "OUTER_IDENTITY")
    with safe_zip(data) as outer:
        component = unique_member(outer, s["package_name"])
        r6 = unique_member(outer, s["r6_name"])
    require(digest(component) == s["package_sha256"], "COMPONENT_IDENTITY")
    require(len(r6) == s["r6_size"], "R6_SIZE")
    with safe_zip(r6):
        pass
    with safe_zip(component) as package:
        dlls = []
        for i in package.infolist():
            if not i.is_dir() and i.filename.lower().endswith(".dll"):
                b = package.read(i)
                dlls.append((digest(b), pe_machine(b)))
    require(dlls.count((s["win32_sha256"], 0x14c)) == 1 and
            dlls.count((s["x64_sha256"], 0x8664)) == 1, "ORIGINAL_DLL_IDENTITY")
    return {"outer_sha256": digest(data), "component_sha256": digest(component),
            "r6_sha256": digest(r6), "win32_sha256": s["win32_sha256"],
            "x64_sha256": s["x64_sha256"], "zip_crc": "PASS",
            "original_execution": "NOT_RUN", "original_observations": 0}

def github_failure_code(stderr):
    # Extract only a fixed HTTP status from the standard CLI failure suffix.
    # Do not log stderr, endpoint, body, request headers or credential.
    match = re.search(rb"\(HTTP (401|403|404|429|500|502|503)\)\s*$", stderr)
    return "GITHUB_HTTP_" + match.group(1).decode("ascii") if match else "GITHUB_REQUEST"

class GitHub:
    def __init__(self, token, config_dir):
        require(bool(token), "TOKEN_MISSING")
        self.env = {k:v for k,v in os.environ.items()
                    if k not in ("ST_R6_VAULT_TOKEN", "ST_R6_SPEC", "ST_R6_RETURN_TOKEN",
                                 "GH_TOKEN", "GITHUB_TOKEN", "GH_DEBUG", "GH_ENTERPRISE_TOKEN",
                                 "GITHUB_ENTERPRISE_TOKEN", "GH_HOST", "GH_CONFIG_DIR")}
        self.env.update(GH_TOKEN=token, GH_HOST="github.com", GH_CONFIG_DIR=str(config_dir),
                        GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1",
                        GH_NO_EXTENSION_UPDATE_NOTIFIER="1")

    def raw(self, *args):
        p = subprocess.run(["gh", "api", *args], env=self.env, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=90, check=False)
        require(p.returncode == 0, github_failure_code(p.stderr))
        return p.stdout

    def json(self, path, *args):
        return json.loads(self.raw(path, *args))

    def pages(self, path):
        pages = json.loads(self.raw("--paginate", "--slurp", path))
        require(isinstance(pages, list) and all(isinstance(p, list) for p in pages), "PAGINATION")
        return [v for page in pages for v in page]

    def asset(self, repo, asset_id):
        return self.raw("repos/"+repo+"/releases/assets/"+str(asset_id),
                        "-H", "Accept: application/octet-stream")

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def denied(url, accept):
    require(url.startswith(("https://api.github.com/repos/", "https://github.com/lxsdd/")),
            "ANONYMOUS_ENDPOINT")
    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "r6-boundary"})
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=20):
            raise Refusal("ANONYMOUS_ACCESS")
    except urllib.error.HTTPError as e:
        require(e.code in (401, 403, 404), "ANONYMOUS_NOT_DENIED")

def owner_only(api, repo, private):
    prefix = "repos/"+repo
    if private: stage("VAULT_REPO_METADATA")
    m = api.json(prefix)
    require(m["full_name"] == repo and m["owner"]["login"] == OWNER
            and m["private"] is private, "REPO_IDENTITY")
    if private: stage("VAULT_COLLABORATOR_LIST")
    users = api.pages(prefix+"/collaborators?affiliation=all&per_page=100")
    require(all(isinstance(u.get("permissions"), dict) and
                all(type(u["permissions"].get(k)) is bool for k in ("pull","push","admin"))
                for u in users), "ACL_SHAPE")
    for u in users:
        rights = u["permissions"]
        if private or any(rights.get(k) is True for k in ("push","maintain","admin")):
            require(u["login"] == OWNER, "ADDITIONAL_PRINCIPAL")
    if private: stage("VAULT_OWNER_PERMISSION")
    require(api.json(prefix+"/collaborators/"+OWNER+"/permission")["permission"] == "admin",
            "OWNER_PERMISSION")

def release_path(repo, rid):
    return "repos/"+repo+"/releases/"+str(rid)

def anonymous_asset(repo, rid, asset):
    browser = asset["browser_download_url"]
    require(browser.startswith("https://github.com/"+repo+"/releases/download/"), "BROWSER_ENDPOINT")
    denied("https://api.github.com/"+release_path(repo,rid), "application/vnd.github+json")
    denied("https://api.github.com/repos/"+repo+"/releases/assets/"+str(asset["id"]),
           "application/octet-stream")
    denied(browser, "application/octet-stream")

def internal_reference_asset(release, s):
    # This is not a product release or public release authorization. The
    # caller must first verify the exact private repository and owner ACL.
    require(release["id"] == s["release_id"] and release["draft"] is False
            and release["prerelease"] is True
            and release["tag_name"] == INTERNAL_REFERENCE_TAG
            and isinstance(release.get("published_at"), str)
            and bool(release["published_at"]) and len(release["assets"]) == 1,
            "VAULT_INTERNAL_REFERENCE")
    a = release["assets"][0]
    require(a["id"] == s["asset_id"] and a["name"] == s["asset_name"]
            and a["size"] == s["size"] and a["digest"] == "sha256:"+s["sha256"], "VAULT_ASSET")
    return a

def internal_reference_tag(ref):
    require(ref["ref"] == "refs/tags/"+INTERNAL_REFERENCE_TAG
            and ref["object"]["type"] == "commit"
            and isinstance(ref["object"]["sha"], str)
            and re.fullmatch(r"[a-f0-9]{40}", ref["object"]["sha"]),
            "VAULT_INTERNAL_TAG")

def vault_asset(api, s):
    stage("VAULT_ACL")
    owner_only(api, VAULT, True)
    stage("VAULT_INTERNAL_REFERENCE_METADATA")
    release = api.json(release_path(VAULT, s["release_id"]))
    a = internal_reference_asset(release, s)
    stage("VAULT_INTERNAL_TAG")
    ref = api.json("repos/"+VAULT+"/git/ref/tags/"+INTERNAL_REFERENCE_TAG)
    internal_reference_tag(ref)
    stage("VAULT_ANONYMOUS_DENIAL")
    anonymous_asset(VAULT, s["release_id"], a)
    return a

def confidential_receipt(api, data, tmp, run_id, sha):
    """Reuse the already qualified owner-only draft return mechanism, verify each transfer."""
    prefix = "repos/"+DEST
    tag = "smart-tempo-r6-transport-"+run_id
    name = "reference-transport-receipt.json"
    owner_only(api, DEST, False)
    require(not any(x["tag_name"] == tag for x in api.pages(prefix+"/releases?per_page=100")),
            "RETURN_ALREADY_EXISTS")
    require(not api.json(prefix+"/git/matching-refs/tags/"+tag), "RETURN_TAG_EXISTS")
    rid = None
    try:
        created = json.loads(api.raw("--method", "POST", prefix+"/releases",
                             "-f", "tag_name="+tag, "-f", "target_commitish="+sha,
                             "-f", "name=Smart Tempo protected reference transport receipt",
                             "-F", "draft=true", "-F", "prerelease=false"))
        rid = created["id"]
        path = release_path(DEST, rid)
        current = api.json(path)
        require(current["draft"] is True and current["tag_name"] == tag and not current["assets"],
                "RETURN_DRAFT_ADMISSION")
        denied("https://api.github.com/"+path, "application/vnd.github+json")
        owner_only(api, DEST, False)
        out = pathlib.Path(tmp)/name
        out.write_bytes(data)
        upload_url = "https://uploads.github.com/"+path+"/assets?name="+name
        require(current["upload_url"].split("{",1)[0]+"?name="+name == upload_url,
                "RETURN_UPLOAD_ENDPOINT")
        a = json.loads(api.raw("--method", "POST", upload_url, "-H",
                               "Content-Type: application/octet-stream", "--input", str(out)))
        current = api.json(path)
        require(current["draft"] is True and current["tag_name"] == tag
                and len(current["assets"]) == 1 and current["assets"][0]["id"] == a["id"]
                and a["name"] == name and a["size"] == len(data)
                and a["digest"] == "sha256:"+digest(data), "RETURN_ASSET")
        require(api.asset(DEST, a["id"]) == data, "RETURN_BYTE_READBACK")
        anonymous_asset(DEST, rid, a)
        owner_only(api, DEST, False)
        require(not api.json(prefix+"/git/matching-refs/tags/"+tag), "RETURN_PUBLIC_TAG")
        return
    except Exception:
        if rid is not None:
            api.raw("--method", "DELETE", release_path(DEST,rid))
            require(not any(x["id"] == rid for x in api.pages(prefix+"/releases?per_page=100")),
                    "RETURN_CLEANUP")
        raise

def real():
    stage("CONTEXT")
    admit_context(os.environ)
    stage("SPEC")
    s = spec_parse(os.environ.get("ST_R6_SPEC", ""))
    stage("TOKEN_SETUP")
    with tempfile.TemporaryDirectory(prefix="r6-protected-") as tmp:
        vault = GitHub(os.environ.get("ST_R6_VAULT_TOKEN"), pathlib.Path(tmp)/"vault-gh")
        target = GitHub(os.environ.get("ST_R6_RETURN_TOKEN"), pathlib.Path(tmp)/"return-gh")
        # No archive code, DLL, shell hook, checkout or external dependency is executed.
        # Check both trust boundaries before reading the private payload.
        stage("RETURN_ACL")
        owner_only(target, DEST, False)
        vault_asset(vault, s)
        stage("VAULT_DOWNLOAD")
        data = vault.asset(VAULT, s["asset_id"])
        stage("ARCHIVE_IDENTITY")
        receipt = inspect_reference(data, s)
        stage("VAULT_RECHECK")
        vault_asset(vault, s)
        receipt.update({"schema": 1, "scope":"REFERENCE_TRANSPORT_ONLY",
                        "source_commit":os.environ["GITHUB_SHA"], "run_id":os.environ["GITHUB_RUN_ID"],
                        "private_asset_id":s["asset_id"], "private_release_id":s["release_id"],
                        "archive_bytes":len(data), "vault_acl":"PASS", "vault_anonymous_denial":"PASS",
                        "original_execution":"NOT_RUN", "original_observations":0})
        stage("RETURN_DRAFT_TRANSFER")
        confidential_receipt(target, json.dumps(receipt,sort_keys=True).encode("utf-8"), tmp,
                             os.environ["GITHUB_RUN_ID"], os.environ["GITHUB_SHA"])
        del data
        stage("TEMP_CLEANUP")
    stage("COMPLETE")
    print("R6_PROTECTED_INTAKE_AND_CONFIDENTIAL_RECEIPT=PASS; ORIGINAL_EXECUTION=NOT_RUN")

def selftest():
    import unittest
    def make_zip(items):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
            for n,d in items:
                z.writestr(n,d)
        return b.getvalue()
    def pe(machine):
        b = bytearray(80); b[:2]=b"MZ"; struct.pack_into("<I", b,60,64)
        b[64:68]=b"PE\0\0"; struct.pack_into("<H",b,68,machine); return bytes(b)
    x86,x64=pe(0x14c),pe(0x8664)
    pkg=make_zip([("x86/foo.dll",x86),("x64/foo.dll",x64)])
    r6=make_zip([("README.txt",b"synthetic harmless")])
    outer=make_zip([("input.fb2k-component",pkg),("r6.zip",r6)])
    s={"release_id":1,"asset_id":2,"asset_name":"input.zip","size":len(outer),
       "sha256":digest(outer),"package_name":"input.fb2k-component","package_sha256":digest(pkg),
       "win32_sha256":digest(x86),"x64_sha256":digest(x64),"r6_name":"r6.zip","r6_size":len(r6)}
    class Tests(unittest.TestCase):
        def test_positive(self):
            self.assertEqual(inspect_reference(outer,s)["original_observations"],0)
        def test_outer_digest(self):
            with self.assertRaises(Refusal): inspect_reference(outer,dict(s,sha256="0"*64))
        def test_inner_digest(self):
            with self.assertRaises(Refusal): inspect_reference(outer,dict(s,package_sha256="0"*64))
        def test_wrong_architecture(self):
            with self.assertRaises(Refusal): inspect_reference(outer,dict(s,win32_sha256=digest(x64)))
        def test_r6_size(self):
            with self.assertRaises(Refusal): inspect_reference(outer,dict(s,r6_size=1))
        def test_traversal(self):
            with self.assertRaises(Refusal): safe_zip(make_zip([("../escape",b"x")]))
        def test_case_alias(self):
            with self.assertRaises(Refusal): safe_zip(make_zip([("A",b"x"),("a",b"y")]))
        def test_spec_duplicate(self):
            with self.assertRaises(Refusal): spec_parse('{"size":1,"size":2}')
        def test_spec_valid(self):
            self.assertEqual(spec_parse(json.dumps(s)),s)
        def test_wrong_context(self):
            with self.assertRaises(Refusal): admit_context({"GITHUB_EVENT_NAME":"pull_request"})
        def test_context_positive(self):
            e={"GITHUB_REPOSITORY":DEST,"GITHUB_REF":BRANCH,"GITHUB_EVENT_NAME":"push",
               "GITHUB_ACTOR":OWNER,"GITHUB_TRIGGERING_ACTOR":OWNER,"GITHUB_RUN_ATTEMPT":"1",
               "GITHUB_RUN_ID":"1","GITHUB_SHA":"a"*40}
            admit_context(e)
            for k in ("GITHUB_ACTOR","GITHUB_REF","GITHUB_TRIGGERING_ACTOR","GITHUB_RUN_ATTEMPT"):
                with self.assertRaises(Refusal): admit_context(dict(e,**{k:"wrong"}))
        def test_diagnostic_never_echoes_arbitrary_message(self):
            private = "synthetic-secret-DO-NOT-LOG"
            for error in (Refusal(private), ValueError(private), KeyError(private), OSError(private)):
                self.assertNotIn(private, safe_failure(error))
            self.assertIn("REASON=TOKEN_MISSING", safe_failure(Refusal("TOKEN_MISSING")))
            self.assertIn("REASON=UNCLASSIFIED_REFUSAL", safe_failure(Refusal(private)))
        def test_diagnostic_stages_are_fixed(self):
            previous = _STAGE
            try:
                stage("VAULT_DOWNLOAD")
                self.assertIn("STAGE=VAULT_DOWNLOAD", safe_failure(Refusal("GITHUB_REQUEST")))
                with self.assertRaises(Refusal): stage("untrusted-secret")
                self.assertNotIn("untrusted-secret", safe_failure(Refusal("GITHUB_REQUEST")))
            finally:
                stage(previous)
        def test_http_status_is_redacted(self):
            self.assertEqual(github_failure_code(b"gh: private data (HTTP 403)\n"), "GITHUB_HTTP_403")
            self.assertEqual(github_failure_code(b"arbitrary confidential text"), "GITHUB_REQUEST")
            self.assertEqual(github_failure_code(b"gh: data (HTTP 418)"), "GITHUB_REQUEST")
            self.assertNotIn("private data", safe_failure(Refusal(github_failure_code(b"gh: private data (HTTP 403)"))))
        def test_internal_reference_state(self):
            s = {"release_id": 1, "asset_id": 2, "asset_name": "synthetic.zip",
                 "size": 3, "sha256": "a"*64}
            a = {"id": 2, "name": "synthetic.zip", "size": 3, "digest": "sha256:"+"a"*64}
            r = {"id": 1, "draft": False, "prerelease": True,
                 "tag_name": INTERNAL_REFERENCE_TAG, "published_at": "2026-12-12T00:00:00Z",
                 "assets": [a]}
            self.assertEqual(internal_reference_asset(r, s), a)
            for k, v in (("id", 3), ("draft", True), ("prerelease", False),
                         ("tag_name", "v2.1.0"), ("published_at", None), ("assets", [a, a])):
                with self.assertRaises(Refusal):
                    internal_reference_asset(dict(r, **{k: v}), s)
            with self.assertRaises(Refusal):
                internal_reference_asset(dict(r, assets=[dict(a, digest="sha256:"+"b"*64)]), s)
        def test_internal_reference_tag(self):
            ref = {"ref": "refs/tags/"+INTERNAL_REFERENCE_TAG,
                   "object": {"type": "commit", "sha": "a"*40}}
            internal_reference_tag(ref)
            with self.assertRaises(Refusal):
                internal_reference_tag(dict(ref, ref="refs/tags/v2.1.0"))
            with self.assertRaises(Refusal):
                internal_reference_tag(dict(ref, object={"type": "blob", "sha": "a"*40}))
        def test_private_acl(self):
            class Fake:
                def json(self,path):
                    if path.endswith("/permission"): return {"permission":"admin"}
                    return {"full_name":VAULT,"owner":{"login":OWNER},"private":True}
                def pages(self,path):
                    return [{"login":"other","permissions":{"pull":True,"push":False,"admin":False}}]
            with self.assertRaises(Refusal): owner_only(Fake(),VAULT,True)
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
    require(result.wasSuccessful(),"SELFTEST")

if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--selftest"]:
            selftest()
        elif sys.argv[1:] == ["--protected-transfer"]:
            real()
        else:
            raise Refusal("MODE")
    except Exception as exc:
        # Fixed allowlisted codes only: no exception strings or private details.
        print(safe_failure(exc), file=sys.stderr)
        sys.exit(1)
