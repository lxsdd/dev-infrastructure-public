import hashlib, json, os, pathlib, re, struct, subprocess, urllib.request, urllib.error, zipfile
repo="lxsdd/dev-infrastructure-public"
prefix="repos/"+repo
sha="a0f91675a22481ee6d7a5cee7abf1720f3b57899"
tree="a5167b11b5384e4f3e891b75878fec75a7fa7856"
tag_prefix="studio-private-a0f9167-"
tag=tag_prefix+os.environ["GITHUB_RUN_ID"]
root=pathlib.Path("out/regular-package-qa")/("MMS-local-"+sha)
def require(ok,message):
    if not ok: raise RuntimeError(message)
def gh(*args,binary=False):
    result=subprocess.run(["gh",*args],capture_output=True,check=False,timeout=120)
    require(result.returncode==0,"GitHub request refused")
    return result.stdout if binary else result.stdout.decode("utf-8")
def api(path):
    return json.loads(gh("api",path))
def pages(path):
    obj=json.loads(gh("api","--paginate","--slurp",path))
    require(isinstance(obj,list) and all(isinstance(p,list) for p in obj),"invalid paginated inventory")
    return [u for p in obj for u in p]
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None
def denied(url,accept):
    req=urllib.request.Request(url,headers={"Accept":accept,"User-Agent":"private-delivery-boundary"})
    try:
        with urllib.request.build_opener(NoRedirect()).open(req,timeout=20):
            raise RuntimeError("anonymous access not denied")
    except urllib.error.HTTPError as e:
        require(e.code in (401,403,404),"anonymous response not definitive denial")
def acl():
    meta=api(prefix)
    require(meta["owner"]["login"]=="lxsdd" and meta["full_name"]==repo and not meta["private"],"unexpected delivery repository")
    writers=[u["login"] for u in pages(prefix+"/collaborators?affiliation=all&per_page=100") if any(u.get("permissions",{}).get(k) is True for k in ("push","maintain","admin"))]
    require(all(u=="lxsdd" for u in writers),"additional write principals")
    require(api(prefix+"/collaborators/lxsdd/permission")["permission"]=="admin","owner authorization not confirmed")
def no_tag():
    require(not api(prefix+"/git/matching-refs/tags/"+tag),"unexpected public tag")
def digest(b):
    return hashlib.sha256(b).hexdigest()
def machine(b):
    require(len(b)>64 and b[:2]==b"MZ","invalid PE")
    off=struct.unpack_from("<I",b,60)[0]
    require(off+6<=len(b) and b[off:off+4]==b"PE\0\0","invalid PE signature")
    return struct.unpack_from("<H",b,off+4)[0]
files=list(root.glob("*.fb2k-component"))
require(len(files)==1 and re.fullmatch(r"foo_music_metadata_studio-[A-Za-z0-9.-]+\.fb2k-component",files[0].name),"wrong package inventory")
file=files[0]
raw=file.read_bytes()
sha256=digest(raw)
manifest={}
for line in (root/"BUILD-MANIFEST.txt").read_text(encoding="utf-8-sig").splitlines():
    k,v=line.split("=",1)
    require(k not in manifest,"duplicate manifest key")
    manifest[k]=v
for k,v in {"commit":sha,"write_mode":"readonly","analysis_only":"true","physical_tags_write_enabled":"false",
            "external_cue_write_enabled":"false","embedded_cue_write_enabled":"false","file_operations_write_enabled":"false",
            "archive_dll_readback":"PASS","status":"PASS","component_sha256":sha256}.items():
    require(manifest.get(k)==v,"retained manifest mismatch")
require((root/"SHA256SUMS.txt").read_text(encoding="ascii").strip()==sha256+"  "+file.name,"sidecar mismatch")
def archive_check(data):
    import io
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        require(z.testzip() is None,"archive CRC failed")
        require({n.replace("\\","/") for n in z.namelist() if not n.endswith("/")}==
                {"foo_music_metadata_studio.dll","x64/foo_music_metadata_studio.dll"},"archive inventory mismatch")
        for member,key,mach in [("foo_music_metadata_studio.dll","root_dll_sha256",0x14c),("x64/foo_music_metadata_studio.dll","x64_dll_sha256",0x8664)]:
            b=z.read(member)
            require(digest(b)==manifest[key] and machine(b)==mach,"DLL hash/PE mismatch")
archive_check(raw)
acl()
require(not any(x["tag_name"].startswith(tag_prefix) for x in pages(prefix+"/releases?per_page=100")),"existing candidate draft; no duplicate delivery")
row={"source_sha":sha,"source_tree":tree,"package":file.name,"package_sha256":sha256,"size":len(raw),
     "win32_dll_sha256":manifest["root_dll_sha256"],"x64_dll_sha256":manifest["x64_dll_sha256"],
     "write_mode":"readonly","host_package_identity":"PASS","migration_scope":"original SDK regression both architectures and exact historic source/schema admission; owner profile not installed",
     "prior_qualification_runs":[48991212300,48991212277],"transport_reference_run":48813971145,
     "delivery_run":os.environ["GITHUB_RUN_ID"]}
body="PRIVATE OWNER CANDIDATE ONLY — never publish. Exact Music Metadata Studio + Precision CUE regular read-only package.\n"+json.dumps(row,indent=2,sort_keys=True)
release_id=None
success=False
try:
    created=json.loads(gh("api","--method","POST",prefix+"/releases","-f","tag_name="+tag,"-f","target_commitish="+os.environ["GITHUB_SHA"],"-f","name=Music Metadata Studio PRIVATE candidate (do not publish)","-f","body="+body,"-F","draft=true","-F","prerelease=false"))
    release_id=created["id"]
    current=api(prefix+"/releases/"+str(release_id))
    require(current["draft"] is True and current["tag_name"]==tag and not current["assets"],"draft admission failed")
    no_tag()
    denied("https://api.github.com/"+prefix+"/releases/"+str(release_id),"application/vnd.github+json")
    acl()
    url=current["upload_url"].split("{",1)[0]+"?name="+file.name
    require(url=="https://uploads.github.com/"+prefix+"/releases/"+str(release_id)+"/assets?name="+file.name,"unexpected upload endpoint")
    asset=json.loads(gh("api","--method","POST",url,"-H","Content-Type: application/octet-stream","--input",str(file)))
    aid=asset["id"]
    require(asset["name"]==file.name and asset["size"]==len(raw) and asset.get("digest")=="sha256:"+sha256,"uploaded metadata mismatch")
    downloaded=gh("api",prefix+"/releases/assets/"+str(aid),"-H","Accept: application/octet-stream",binary=True)
    require(downloaded==raw and digest(downloaded)==sha256,"authenticated private download mismatch")
    archive_check(downloaded)
    denied("https://api.github.com/"+prefix+"/releases/assets/"+str(aid),"application/octet-stream")
    browser=asset["browser_download_url"]
    require(browser.startswith("https://github.com/"+repo+"/releases/download/"),"unexpected browser asset URL")
    denied(browser,"application/octet-stream")
    current=api(prefix+"/releases/"+str(release_id))
    require(current["draft"] is True and not current.get("published_at") and len(current["assets"])==1 and current["assets"][0]["id"]==aid,"final draft inventory mismatch")
    no_tag()
    acl()
    denied("https://api.github.com/"+prefix+"/releases/"+str(release_id),"application/vnd.github+json")
    success=True
    print("MMS_PRIVATE_DRAFT_DELIVERY=PASS; ANONYMOUS_DENIAL=PASS; NO_PUBLIC_TAG=PASS SHA256="+sha256,flush=True)
finally:
    if release_id is not None and not success:
        gh("api","--method","DELETE",prefix+"/releases/"+str(release_id))
        require(not any(x["id"]==release_id for x in pages(prefix+"/releases?per_page=100")),"failed delivery draft cleanup not proven")
