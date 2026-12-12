"""LightCadence package adapter; reuse qualified Studio/Discogger draft boundary."""
import hashlib, json, os, pathlib, re, subprocess, urllib.request, urllib.error, tarfile, io
repo="lxsdd/dev-infrastructure-public"
prefix="repos/"+repo
config=json.loads(pathlib.Path("delivery-infrastructure/qa/lightcadence-private-candidate.json").read_text())
sha=config["source_sha"]
tree=config["source_tree"]
tag_prefix="lightcadence-private-"+sha+"-"
tag=tag_prefix+os.environ["GITHUB_RUN_ID"]
root=pathlib.Path.home()/("lightcadence-delivery-"+os.environ["GITHUB_RUN_ID"])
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

file=root/("LightCadence-NAS-"+sha[:12]+".tar.gz")
raw=file.read_bytes()
sha256=digest(raw)
receipt=json.loads((root/"qualified.json").read_text())
require(receipt=={"source_sha":sha,"source_tree":tree,"package_sha256":sha256,"size":len(raw),"extracted_manifest":"PASS","native_container":"PASS","engine_tests":"PASS","frontend_identity":"PASS","ha_runtime":"PASS"},"actual package qualification receipt mismatch")
def archive_check(data):
    with tarfile.open(fileobj=io.BytesIO(data),mode="r:gz") as z:
        members=z.getmembers()
        names=[m.name for m in members]
        require(len(names)==len(set(names)),"duplicate archive member")
        require(all((m.isfile() or m.isdir()) and not m.name.startswith("/") and ".." not in pathlib.PurePosixPath(m.name).parts for m in members),"unsafe archive inventory")
        manifest=json.load(z.extractfile("build-manifest.json"))
        require(manifest["source_sha"]==sha and manifest["mode"]=="hardware_candidate","manifest source or mode")
        actual={m.name:digest(z.extractfile(m).read()) for m in members if m.isfile() and m.name!="build-manifest.json"}
        require(actual==manifest["files"],"archive member digest mismatch")
        needed={".dockerignore","Dockerfile","compose.yaml","compose.library.yaml","compose.hardware-test.yaml","compose.simulation.yaml","frontend-lock.json","engine/lightcadence_engine/server.py","custom_components/lightcadence/manifest.json","custom_components/lightcadence/frontend/panel.js"}
        require(needed<=actual.keys(),"required runtime files missing")
        require(all(n in needed or n.startswith("engine/") or n.startswith("custom_components/lightcadence/") for n in actual),"unexpected archive files")
        return len(actual),digest(z.extractfile("build-manifest.json").read())
count,manifest_hash=archive_check(raw)
acl()
require(not any(x["tag_name"].startswith(tag_prefix) for x in pages(prefix+"/releases?per_page=100")),"existing candidate draft; no duplicate delivery")
row={**receipt,"package":file.name,"manifest_sha256":manifest_hash,"manifest_file_count":count,
     "prior_qualification_run":config["qualification_run"],"prior_qualification_job":config["qualification_job"],
     "transport_reference_run":48813971145,"delivery_run":os.environ["GITHUB_RUN_ID"],"owner_installation":"NOT_RUN"}
body="PRIVATE OWNER CANDIDATE ONLY — never publish. Exact LightCadence sealed NAS hardware candidate.\n"+json.dumps(row,indent=2,sort_keys=True)
release_id=None
success=False
try:
    created=json.loads(gh("api","--method","POST",prefix+"/releases","-f","tag_name="+tag,"-f","target_commitish="+os.environ["GITHUB_SHA"],"-f","name=LightCadence PRIVATE NAS candidate (do not publish)","-f","body="+body,"-F","draft=true","-F","prerelease=false"))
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
    print("LC_PRIVATE_DRAFT_DELIVERY=PASS; ANONYMOUS_DENIAL=PASS; NO_PUBLIC_TAG=PASS SHA256="+sha256,flush=True)
finally:
    if release_id is not None and not success:
        gh("api","--method","DELETE",prefix+"/releases/"+str(release_id))
        require(not any(x["id"]==release_id for x in pages(prefix+"/releases?per_page=100")),"failed delivery draft cleanup not proven")
