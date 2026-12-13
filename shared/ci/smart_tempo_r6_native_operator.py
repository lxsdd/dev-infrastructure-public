"""Orchestrate the original R6 operator on actual disposable hosts.
Existing verified transport is imported without changing it. No mock log creation.
Private input/output never becomes an Actions artifact or public log.
"""
import importlib.util
import io
import json
import os
import pathlib
import re
import shutil
import stat
import subprocess
import sys
import traceback
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("r6_transport", HERE/"smart_tempo_reference_transport.py")
t = importlib.util.module_from_spec(spec)
spec.loader.exec_module(t)
t.admit_context(os.environ)
RUN = os.environ["GITHUB_RUN_ID"]
ROOT = pathlib.Path(os.environ["RUNNER_TEMP"]).resolve()/("r6-native-"+RUN)
OUT = ROOT/"results"
HOST = HERE/"smart_tempo_r6_native_host.ps1"
MANIFESTS = (
    "d4cdb1b007a1153b15805f1f1e71ae6e2a659808ef62edcd9e42785ee4691dcb",
    "05e9e149c342a351514652c4a6ff418397503f611ae825e5686d6313d9948547",
    "0795b494f36dfd9f718aec65a4dbcc1ac36ed81ddec1db1f3ddcdb41ec6877e9",
    "547377133409758649378c2417dfc270215c4a68472bd2b9eac37c1eb6555535",
    "ba8773ca34a4cfc2f402559b9175beee4b476f6f4f0fbbd641e35cacd656dbc3",
    "2d184be31dc7b6d7259256fa5763aefcb1399260520f5255e57ae146dada988d",
    "fb44a47d94b7f195bc583fae608b6c51f5b9342fd2cef95231e6038fd027ce10",
    "ec10ce6831fc741dbe0bfd306d9fe598482b7e0a98e3bde890247eeedd94a366",
    "c4fc3e2ca1e8c9450da9830358d10df55884ec959b87d59cc26b9dceb5674cf5",
    "ddc89b1ebfd52326435429736d343fdf30ccc21850d896c0c1d823c168cddf33")
TERMINAL = re.compile(r"^foo_smart_tempo: \[([^\]\r\n]+)\] Final Output: (.+)$",re.M)
def need(ok, msg):
    if not ok: raise RuntimeError(msg)
def dump(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj,sort_keys=True,ensure_ascii=False,indent=2),encoding="utf-8")
def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"),object_pairs_hook=t.unique_object)
def filehash(path):
    return t.digest(path.read_bytes())
def child_env():
    return {k:v for k,v in os.environ.items()
            if not any(w in k.upper() for w in ("TOKEN","SECRET","PASSWORD","CREDENTIAL"))
            and k not in ("GH_HOST","GH_CONFIG_DIR","ST_R6_SPEC","GITHUB_ENV","GITHUB_OUTPUT","GITHUB_PATH","GITHUB_STEP_SUMMARY")}
def command(args, log, cwd=None, timeout=600):
    log.parent.mkdir(parents=True,exist_ok=True)
    with log.open("ab") as f:
        p = subprocess.run([str(x) for x in args],cwd=cwd,env=child_env(),
                           stdout=f,stderr=subprocess.STDOUT,timeout=timeout,check=False)
    log_id=log.relative_to(OUT).as_posix() if log.is_relative_to(OUT) else log.name
    need(p.returncode==0,"actual subprocess failed: "+log_id)
def intake():
    need(not ROOT.exists(),"existing runner-local execution")
    ROOT.mkdir()
    OUT.mkdir()
    s=t.spec_parse(os.environ.get("ST_R6_SPEC",""))
    vault=t.GitHub(os.environ.get("ST_R6_VAULT_TOKEN"),ROOT/"vault-gh")
    target=t.GitHub(os.environ.get("ST_R6_RETURN_TOKEN"),ROOT/"return-gh")
    t.owner_only(target,t.DEST,False)
    t.vault_asset(vault,s)
    data=vault.asset(t.VAULT,s["asset_id"])
    binding=t.inspect_reference(data,s)
    t.vault_asset(vault,s)
    with t.safe_zip(data) as z:
        pkg=t.unique_member(z,s["package_name"])
        r6=t.unique_member(z,s["r6_name"])
    (ROOT/"original.fb2k-component").write_bytes(pkg)
    op=ROOT/"operator"
    op.mkdir()
    with t.safe_zip(r6) as z:
        # Windows-specific path validation before extracting the exact pinned archive.
        for item in z.infolist():
            for part in pathlib.PurePosixPath(item.filename.rstrip("/")).parts:
                need(not any(c in part for c in '<>:"|?*') and
                     not re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?",part),
                     "unsafe archive path")
        z.extractall(op)
    with t.safe_zip(pkg) as z:
        for arch,machine,key in (("x86",0x14c,"win32_sha256"),("x64",0x8664,"x64_sha256")):
            matches=[z.read(i) for i in z.infolist()
                     if not i.is_dir() and i.filename.lower().endswith(".dll") and
                     t.digest(z.read(i))==s[key]]
            need(len(matches)==1 and t.pe_machine(matches[0])==machine,"DLL identity")
            dst=ROOT/"dll"/arch/"foo_smart_tempo.dll"
            dst.parent.mkdir(parents=True)
            dst.write_bytes(matches[0])
    roots=[p.parent for p in op.rglob("release_session.py")
           if (p.parent/"bulk_session.py").is_file() and (p.parent/"release_compare.py").is_file()]
    need(len(roots)==1,"original R6 CLI inventory")
    dump(ROOT/"input-binding.json",{"identity":binding,"operator_dir":str(roots[0]),
         "operator_hashes":{n:filehash(roots[0]/n) for n in ("release_session.py","bulk_session.py","release_compare.py")}})
    dump(OUT/"state.json",{"schema":1,"status":"INTAKE_PASS","pilot":{},"sealed":{"x86":0,"x64":0},
                           "verified_original_observations":0,"source_commit":os.environ["GITHUB_SHA"],"run_id":RUN})
    print("R6_CURRENT_ORIGINAL_INPUT_ADMITTED=PASS",flush=True)
    request=load(HERE.parents[1]/"qa"/"smart-tempo-210-reference-request.json")
    if "resume_run_id" in request:
        admit_resume(target,request)
    print("R6_NATIVE_INPUT_ADMISSION=PASS",flush=True)
HOLD_COMPATIBILITY="R6_210_EXTENDED_EXPLICIT_HOLD_20261213"
ORIGINAL_CAPTURE_SHA256="f6dcf795da4ad9613cabd0c32ea353ea11af88b00db6341a57bbef27a8824837"
# Only the observed explicit hold grammar; no generic unknown-output fallback.
HOLD_PATTERN=r'no writable BPM \(existing BPM tag left unchanged\), confidence=0\.0, uncertain=1, policy_reason=mir_review_hold, decision_class=mir-review-hold, decision_note="Hodgkinson/MIR review hold: [A-Za-z0-9_]+"'
RESUME_RUN=49112370945
RESUME_HEAD="07fbc786afff8d41f0079affcbd115f4134bb418"
RESUME_RELEASE=480449920
RESUME_ASSET=874759532
RESUME_SHA256="02849c0b462103aef9328276e0c42c4b18534ed0baa76ce25e41ecbdf38ee3f2"
RESUME_SIZE=482273
RESUME_SHARDS=7
def admit_resume(api,request):
    # Reuse the exact existing confidential result, not a new transport.
    print("R6_RESUME_STAGE=REQUEST",flush=True)
    need(request.get("resume_run_id")==RESUME_RUN,"resume run pin")
    need(request.get("hold_compatibility")==HOLD_COMPATIBILITY,"resume compatibility contract")
    prefix="repos/"+t.DEST
    print("R6_RESUME_STAGE=DESTINATION_ACL",flush=True)
    t.owner_only(api,t.DEST,False)
    print("R6_RESUME_STAGE=SOURCE_RUN",flush=True)
    run=api.json(prefix+"/actions/runs/"+str(RESUME_RUN))
    need(run["head_sha"]==RESUME_HEAD and run["status"]=="completed" and run["conclusion"]=="failure" and
         run["head_branch"]=="qa/smart-tempo-210-r6-reference","resume source run")
    print("R6_RESUME_STAGE=DRAFT_IDENTITY",flush=True)
    path=t.release_path(t.DEST,RESUME_RELEASE)
    release=api.json(path)
    need(release["draft"] is True and not release.get("published_at") and
         release["tag_name"]=="smart-tempo-r6-native-"+str(RESUME_RUN) and len(release["assets"])==1,"resume private draft")
    print("R6_RESUME_STAGE=ASSET_IDENTITY",flush=True)
    a=release["assets"][0]
    need(a["id"]==RESUME_ASSET and a["name"]=="reference-native-results.zip" and
         a["size"]==RESUME_SIZE and a["digest"]=="sha256:"+RESUME_SHA256,"resume asset identity")
    # Release descriptions are a noncanonical presentation layer. The
    # prior receipt was independently read back by the controller, and the
    # exact immutable archive bytes are pinned above. Use its original
    # strict-JSON state as the authoritative machine-readable receipt.
    heading=release["body"].split("\n",1)[0].removesuffix("\r")
    need(heading=="PRIVATE OWNER ONLY — never publish.","resume heading binding")
    print("R6_RESUME_STAGE=ARCHIVE_READBACK",flush=True)
    data=api.asset(t.DEST,RESUME_ASSET)
    need(len(data)==RESUME_SIZE and t.digest(data)==RESUME_SHA256,"resume actual bytes")
    print("R6_RESUME_STAGE=ANONYMOUS_DENIAL",flush=True)
    t.anonymous_asset(t.DEST,RESUME_RELEASE,a)
    print("R6_RESUME_STAGE=ARCHIVE_VALIDATION",flush=True)
    with t.safe_zip(data) as z:
        prior=json.loads(z.read("state.json").decode("utf-8-sig"),object_pairs_hook=t.unique_object)
        need(type(prior) is dict,"resume archived state object")
        expected=json.loads("{\"run_id\":\"49112370945\",\"source_commit\":\"07fbc786afff8d41f0079affcbd115f4134bb418\",\"status\":\"NATIVE_EXECUTION_INCOMPLETE\",\"sealed\":{\"x64\":280,\"x86\":280},\"verified_original_observations\":560,\"pilot\":{\"x64\":{\"host_version\":\"2.26.1.0\",\"label_style\":\"filename\",\"negative\":\"PASS\",\"no_write\":\"PASS\",\"positive\":\"PASS\",\"settings_sha256\":\"2d493c828d572ca50a99219cbcfed52e0af5a7df7853e458f65e5af231c83037\"},\"x86\":{\"host_version\":\"2.26.1.0\",\"label_style\":\"filename\",\"negative\":\"PASS\",\"no_write\":\"PASS\",\"positive\":\"PASS\",\"settings_sha256\":\"2d493c828d572ca50a99219cbcfed52e0af5a7df7853e458f65e5af231c83037\"}},\"hold_compatibility\":{\"changed_file\":\"capture_release_log.py\",\"changed_files\":1,\"contract\":\"R6_210_EXTENDED_EXPLICIT_HOLD_20261213\",\"derived_parser_sha256\":\"2aacb9a9c9d2b464d2bc95f1391a0e0a1e568720b82b702b235714d96d62e87f\",\"derived_tree_sha256\":\"4a42a4f145b1dd00d6dde0518714f436cd615f145e9fb02363bac06dd31e1f8d\",\"differential_cases_per_parser\":21,\"differential_checks\":42,\"original_parser_sha256\":\"f6dcf795da4ad9613cabd0c32ea353ea11af88b00db6341a57bbef27a8824837\",\"original_tree_sha256\":\"521a6391c0b8ce93bc96c8e8d0544dc7b28d5d7df53260fd55ca5108fbf2c8b9\",\"raw_log_rewrite\":false,\"status\":\"PASS\"}}",object_pairs_hook=t.unique_object)
        for key,value in expected.items():
            actual=prior.get(key)
            ok=type(actual) is type(value) and actual==value
            print("R6_RESUME_ARCHIVED_STATE_FIELD="+key+":"+("PASS" if ok else "FAIL"),flush=True)
            need(ok,"resume archived state identity")
        # If the human-facing JSON summary is decodable, cross-check it too.
        # A syntax-only serialization failure cannot invalidate the pinned
        # bytes; duplicates and any actual contradictory values still refuse.
        try:
            presentation=json.loads(release["body"].split("\n",1)[1],object_pairs_hook=t.unique_object)
        except json.JSONDecodeError:
            print("R6_RESUME_PRESENTATION_JSON_UNAVAILABLE_ARCHIVE_AUTHORITATIVE",flush=True)
        else:
            need(type(presentation) is dict,"resume presentation object")
            for key,value in expected.items():
                need(type(presentation.get(key)) is type(value) and presentation[key]==value,"resume presentation contradiction")
            need(presentation.get("archive_sha256")==RESUME_SHA256 and presentation.get("archive_size")==RESUME_SIZE,"resume presentation asset contradiction")
            print("R6_RESUME_PRESENTATION_CROSSCHECK=PASS",flush=True)
        print("R6_RESUME_STAGE=ORIGINAL_INPUT_OPERATOR",flush=True)
        binding=load(ROOT/"input-binding.json")
        need(prior["input_identity"]==binding["identity"] and prior["operator_hashes"]==binding["operator_hashes"],"resume original input/operator identity")
    print("R6_RESUME_STAGE=FINAL_ACL",flush=True)
    t.owner_only(api,t.DEST,False)
    print("R6_RESUME_STAGE=LOCAL_RECEIPT",flush=True)
    (ROOT/"resume-receipt.zip").write_bytes(data)
    print("R6_PREVIOUS_CONFIDENTIAL_RECEIPT_ADMITTED=PASS",flush=True)

def restore_sealed_shard(shard,path,fixtures,state,settings,styles):
    # Restore byte-identical complete prior session seals and revalidate them
    # using the existing original compare command before any missing shard.
    need(0<=shard<RESUME_SHARDS,"resume shard bounds")
    data=(ROOT/"resume-receipt.zip").read_bytes()
    need(t.digest(data)==RESUME_SHA256,"resume archive drift")
    name="shard-%02d"%shard
    with t.safe_zip(data) as z:
        prior=json.loads(z.read("state.json").decode("utf-8-sig"),object_pairs_hook=t.unique_object)
        need(prior["hold_compatibility"]==state["hold_compatibility"],"resume auditor derivative drift")
        need(prior["pilot"]==state["pilot"],"resume actual pilot identity drift")
        need(z.read(name+"/input_manifest.json")== (path/"input_manifest.json").read_bytes(),"resume exact manifest drift")
        for arch in ("x86","x64"):
            prefix=name+"/"+arch+"/"
            ev=OUT/name/arch
            session=path/arch
            need(not ev.exists() and not session.exists(),"resume target exists")
            def read(relative):
                return z.read(prefix+relative)
            def obj(relative):
                return json.loads(read(relative).decode("utf-8-sig"),object_pairs_hook=t.unique_object)
            need(read("settings.json")==settings[arch],"resume settings drift")
            host=obj("host.json")
            binding=load(ROOT/"input-binding.json")
            identity_key="win32_sha256" if arch=="x86" else "x64_sha256"
            need(host["component_sha256"]==binding["identity"][identity_key] and host["host_version"]==state["pilot"][arch]["host_version"] and host["no_auto_write"] is True,"resume host identity")
            result=obj("host-result.json")
            need(result["native_result"] is True and result["no_write"] is True and result["negative"] is False and result["terminal_count"]==40,"resume actual host result")
            nw=obj("no-write.json")
            need(nw["files_before"]==nw["files_after"] and len(nw["files_before"])==40 and
                 nw["metadata_db_before"]==nw["metadata_db_after"] and bool(nw["metadata_db_before"]),"resume no-write evidence")
            expected={f["file"]:f["wav_sha256"] for f in fixtures}
            observed={pathlib.PureWindowsPath(row["file"]).name:row["hash"] for row in nw["files_before"]}
            need(observed==expected,"resume actual input hash inventory")
            raw=read("console.log")
            events=TERMINAL.findall(raw.decode("utf-8-sig").replace("\r\n","\n"))
            labels=labels_for(styles[arch],[path/"inputs"/f["file"] for f in fixtures])
            need(len(events)==40 and len(set(x[0] for x in events))==40 and set(x[0] for x in events)==set(labels),"resume terminal inventory")
            need(read("sealed/bulk-console.log")==raw,"resume exact sealed raw console")
            need(bool(read("sealed/bulk-final.json")),"resume final seal")
            entries=[i for i in z.infolist() if not i.is_dir() and i.filename.startswith(prefix)]
            need(bool(entries),"resume evidence inventory")
            for item in entries:
                rel=pathlib.PurePosixPath(item.filename[len(prefix):])
                need(rel.suffix.lower() in (".json",".log",".txt",".csv") and
                     all(not any(c in part for c in '<>:"|?*') and not re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?",part) for part in rel.parts),"resume file inventory")
                dst=ev.joinpath(*rel.parts)
                need(not dst.exists(),"resume duplicate target")
                dst.parent.mkdir(parents=True,exist_ok=True)
                payload=z.read(item)
                dst.write_bytes(payload)
                if rel.parts[0]=="sealed":
                    seal=session.joinpath(*rel.parts[1:])
                    seal.parent.mkdir(parents=True,exist_ok=True)
                    seal.write_bytes(payload)
            # Original bulk_session.inventory(sealed=True) requires exactly
            # these three immutable files and an unused empty logs directory.
            # The prior return ZIP included files only, not empty directories.
            need({p.name for p in session.iterdir()}=={"pre.json","bulk-console.log","bulk-final.json"} and
                 all(p.is_file() and not p.is_symlink() for p in session.iterdir()),"resume exact archived seal file inventory")
            (session/"logs").mkdir(exist_ok=False)
            need(not any((session/"logs").iterdir()) and not (session/"logs").is_symlink(),"resume empty original bulk log directory")
            for filename in ("pre.json","bulk-console.log","bulk-final.json"):
                need((session/filename).read_bytes()==read("sealed/"+filename),"resume seal readback")
            print("R6_RESUME_EMPTY_BULK_LOG_DIRECTORY_RESTORED=PASS",flush=True)
        # Never rewrite absolute paths, hashes or any previous auditor seal.
        # The unchanged comparator must accept the restored pair as-is.
        report=OUT/(name+"-report.json")
        operator("bulk_session.py",["compare","--package",ROOT/"original.fb2k-component","--manifest",path/"input_manifest.json",
                 "--session-x86",path/"x86","--session-x64",path/"x64","--output",report],OUT/("resume-compare-%02d.log"%shard))
        need(report.is_file(),"resume original comparison missing")
        shutil.copyfile(path/"input_manifest.json",OUT/name/"input_manifest.json")
        for arch in ("x86","x64"):
            state["sealed"][arch]+=40
        state["verified_original_observations"]=sum(state["sealed"].values())
        state["resume"]["revalidated_shards"].append(shard)
        dump(OUT/"state.json",state)
        print("R6_NATIVE_SEALED_COUNT="+str(state["verified_original_observations"]),flush=True)

def tree_inventory(root):
    return {p.relative_to(root).as_posix():filehash(p) for p in sorted(root.rglob("*")) if p.is_file()}
def inventory_digest(items):
    return t.digest(json.dumps(items,sort_keys=True,separators=(",",":")).encode("utf-8"))
def verify_hold_copy(binding, full=False):
    proof=binding["hold_compatibility"]
    original=pathlib.Path(binding["operator_dir"])
    derived=pathlib.Path(binding["compatibility_operator_dir"])
    need(filehash(original/"capture_release_log.py")==proof["original_parser_sha256"],"original parser drift")
    need(filehash(derived/"capture_release_log.py")==proof["derived_parser_sha256"],"derived parser drift")
    for n,h in binding["operator_hashes"].items():
        need(filehash(original/n)==h and filehash(derived/n)==h,"operator drift")
    if full:
        need(inventory_digest(tree_inventory(ROOT/"operator"))==proof["original_tree_sha256"],"original operator tree drift")
        need(inventory_digest(tree_inventory(ROOT/"operator-compatible"))==proof["derived_tree_sha256"],"derived operator tree drift")

def activate_hold_compatibility(state):
    import ast
    binding=load(ROOT/"input-binding.json")
    original_root=ROOT/"operator"
    original=pathlib.Path(binding["operator_dir"])
    parser=original/"capture_release_log.py"
    need(filehash(parser)==ORIGINAL_CAPTURE_SHA256,"original hold parser source pin")
    raw=parser.read_bytes()
    needle=b"if value == 'no writable BPM':"
    need(raw.count(needle)==1,"exact original hold grammar not found")
    replacement=("if value == 'no writable BPM' or re.fullmatch("+repr(HOLD_PATTERN)+", value) is not None:").encode("ascii")
    patched=raw.replace(needle,replacement,1)
    need(patched.count(replacement)==1 and patched.replace(replacement,needle,1)==raw,"nonreversible parser delta")
    ast.parse(patched.decode("utf-8-sig"))
    before=tree_inventory(original_root)
    copy_root=ROOT/"operator-compatible"
    need(not copy_root.exists(),"existing compatibility copy refused")
    shutil.copytree(original_root,copy_root)
    derived=copy_root/original.relative_to(original_root)
    (derived/"capture_release_log.py").write_bytes(patched)
    after=tree_inventory(copy_root)
    parser_key=parser.relative_to(original_root).as_posix()
    need(set(before)==set(after) and [k for k in before if before[k]!=after[k]]==[parser_key],"unapproved operator delta")
    need(tree_inventory(original_root)==before,"original operator modified")

    # Execute the actual original and actual derived parser against identical
    # synthetic fixtures. Only the extended hold result is allowed to differ.
    extended='no writable BPM (existing BPM tag left unchanged), confidence=0.0, uncertain=1, policy_reason=mir_review_hold, decision_class=mir-review-hold, decision_note="Hodgkinson/MIR review hold: protected_review_hold_reason"'
    prefix="foo_smart_tempo: [synthetic.wav] Final Output: "
    selected={"state":"selected","bpm":120.5}
    held={"state":"held","bpm":None}
    refused={"rejected":True}
    cases=[
        ("numeric",prefix+"120.5 BPM",selected,selected),
        ("numeric_comma",prefix+"120,5 BPM",selected,selected),
        ("numeric_metadata",prefix+"120.5 BPM, confidence=98.0, uncertain=0",selected,selected),
        ("bare_hold",prefix+"no writable BPM",held,held),
        ("extended_hold",prefix+extended,refused,held),
        ("wrong_label",prefix.replace("synthetic.wav","other.wav")+extended,refused,refused),
        ("duplicate",prefix+extended+"\n"+prefix+extended,refused,refused),
        ("zero_bpm",prefix+"0 BPM",refused,refused),
        ("nan",prefix+"NaN BPM",refused,refused),
        ("negative",prefix+"-1 BPM",refused,refused),
        ("unknown",prefix+"analysis failed",refused,refused),
        ("truncated",prefix+extended[:-1],refused,refused),
        ("suffix",prefix+extended+" extra",refused,refused),
        ("wrong_uncertain",prefix+extended.replace("uncertain=1","uncertain=0"),refused,refused),
        ("wrong_confidence",prefix+extended.replace("confidence=0.0","confidence=99.0"),refused,refused),
        ("wrong_policy",prefix+extended.replace("policy_reason=mir_review_hold","policy_reason=other"),refused,refused),
        ("wrong_class",prefix+extended.replace("decision_class=mir-review-hold","decision_class=mir-primary"),refused,refused),
        ("wrong_note",prefix+extended.replace("protected_review_hold_reason",""),refused,refused),
        ("incomplete_metadata",prefix+"no writable BPM (existing BPM tag left unchanged)",refused,refused),
        ("foreign_prefix",prefix.replace("foo_smart_tempo","other")+extended,refused,refused),
        ("no_event","analysis error",refused,refused)]
    test_source="""import json,sys
import capture_release_log as parser
cases=json.loads(sys.argv[1])
results={}
for name, text, _, _ in cases:
    try:
        results[name]=parser.terminal_log(text.encode('utf-8'), 'synthetic.wav')
    except (Exception,SystemExit):
        results[name]={'rejected':True}
print(json.dumps(results,sort_keys=True))
"""
    expected_count=len(cases)
    for name,root,index in (("original",original,2),("derived",derived,3)):
        log=OUT/("hold-parser-"+name+".log")
        command([sys.executable,"-B","-c",test_source,json.dumps(cases)],log,cwd=root,timeout=60)
        actual=json.loads(log.read_text(encoding="utf-8-sig").splitlines()[-1])
        need(actual=={row[0]:row[index] for row in cases},"hold parser differential regression failed: "+name)
    need(tree_inventory(original_root)==before and tree_inventory(copy_root)==after,"parser test modified operator tree")
    proof={"contract":HOLD_COMPATIBILITY,"original_parser_sha256":ORIGINAL_CAPTURE_SHA256,
           "derived_parser_sha256":t.digest(patched),"original_tree_sha256":inventory_digest(before),
           "derived_tree_sha256":inventory_digest(after),"changed_file":parser_key,
           "changed_files":1,"differential_cases_per_parser":expected_count,"differential_checks":2*expected_count,
           "status":"PASS","raw_log_rewrite":False}
    binding["hold_compatibility"]=proof
    binding["compatibility_operator_dir"]=str(derived)
    dump(ROOT/"input-binding.json",binding)
    state["hold_compatibility"]=proof
    dump(OUT/"hold-compatibility.json",proof)
    dump(OUT/"state.json",state)
    verify_hold_copy(binding,full=True)
    print("R6_HOLD_COMPATIBILITY_DIFFERENTIAL=PASS",flush=True)

def operator(script,args,log,timeout=600):
    b=load(ROOT/"input-binding.json")
    if "hold_compatibility" in b:
        verify_hold_copy(b)
    root=pathlib.Path(b.get("compatibility_operator_dir",b["operator_dir"]))
    for n,h in b["operator_hashes"].items():
        need(filehash(root/n)==h,"original operator drift")
    command([sys.executable,"-B",root/script,*args],log,cwd=root,timeout=timeout)
def prepare(arch, folder):
    folder.mkdir(parents=True,exist_ok=True)
    command(["pwsh","-NoProfile","-NonInteractive","-Sta","-File",HOST,"-Root",ROOT,
             "-Architecture",arch,"-Mode","Prepare","-Evidence",folder],folder/"prepare.log",timeout=180)
    state=load(folder/"host.json")
    need(state["component_sha256"]==load(ROOT/"input-binding.json")["identity"]["win32_sha256" if arch=="x86" else "x64_sha256"],"loaded DLL identity")
    need(state["no_auto_write"] is True and state["host_version"].startswith("2.26.1"),"native host setting proof")
    return state
def measure(arch, folder, files, negative=False):
    dump(folder/"input-paths.json",[str(p) for p in files])
    args=["pwsh","-NoProfile","-NonInteractive","-Sta","-File",HOST,"-Root",ROOT,
          "-Architecture",arch,"-Mode","Measure","-Evidence",folder]
    if negative: args+=["-Negative"]
    command(args,folder/"measure.log",timeout=600)
    result=load(folder/"host-result.json")
    need(result["no_write"] is True and result["native_result"] is True,"native no-write or result not attested")
    raw=(folder/"console.log").read_bytes()
    text=raw.decode("utf-8-sig")
    found=TERMINAL.findall(text.replace("\r\n","\n"))
    need(len(found)==result["terminal_count"],"native terminal count disagreement")
    return found
def generate(shard):
    path=ROOT/"measurements"/("shard-%02d"%shard)
    operator("release_session.py",["generate","--package",ROOT/"original.fb2k-component","--offline-source",
             "--shard",str(shard),"--output",path],OUT/("generate-%02d.log"%shard),timeout=600)
    m=path/"input_manifest.json"
    need(filehash(m)==MANIFESTS[shard],"original shard manifest mismatch")
    fixtures=load(m)["fixtures"]
    need(len(fixtures)==40 and len({f["case_id"] for f in fixtures})==40,"original fixture count")
    for f in fixtures:
        need(re.fullmatch(r"fixture_[0-9]{3}\.wav",f["file"]) is not None,"original fixture name")
        need(filehash(path/"inputs"/f["file"])==f["wav_sha256"],"original WAV identity")
    return path,fixtures
def style_for(events,files):
    labels=[label for label,value in events]
    need(len(labels)==len(files) and len(set(labels))==len(files),"actual native terminal labels not unique")
    methods={"filename":lambda p:p.name,"stem":lambda p:p.stem,"absolute":lambda p:str(p)}
    styles=[name for name,fn in methods.items() if set(labels)=={fn(p) for p in files}]
    need(len(styles)==1,"actual terminal label scheme not uniquely observed")
    return styles[0]
def labels_for(style,files):
    fn={"filename":lambda p:p.name,"stem":lambda p:p.stem,"absolute":lambda p:str(p)}[style]
    return [fn(p) for p in files]
def filled_template(template,fixtures,labels):
    """Preserve the actual original template shape; no guessed label bindings."""
    ids=[f["case_id"] for f in fixtures]
    files=[f["file"] for f in fixtures]
    by_id=dict(zip(ids,labels))
    by_file=dict(zip(files,labels))
    def fill(obj):
        if isinstance(obj,dict):
            if set(obj)==set(ids) and all(v is None or isinstance(v,str) for v in obj.values()):
                return {k:by_id[k] for k in obj}
            if set(obj)==set(files) and all(v is None or isinstance(v,str) for v in obj.values()):
                return {k:by_file[k] for k in obj}
            if "labels" in obj:
                out=dict(obj);out["labels"]=fill(obj["labels"]);return out
        if isinstance(obj,list) and len(obj)==40 and all(isinstance(row,dict) and "case_id" in row for row in obj):
            need({row["case_id"] for row in obj}==set(ids),"original labels inventory")
            out=[]
            for row in obj:
                choices=[k for k in ("label","console_label","log_label") if k in row]
                need(len(choices)==1,"original label field not explicit")
                out.append(dict(row,**{choices[0]:by_id[row["case_id"]]}))
            return out
        raise RuntimeError("unrecognized original labels template; no guessed binding")
    return fill(template)
def failed_audit_console(error):
    # Only the exact failed synthetic batch session is eligible.
    match=re.search(r"actual subprocess failed: (shard-0[0-9]/(?:x86|x64)/(?:inspect|seal)\.log)(?:\s|$)",error)
    return match.group(1).rsplit("/",1)[0]+"/console.log" if match else None

def terminal_evidence(raw, source):
    # Read-only diagnostic projection, never used to satisfy the original auditor.
    text=raw.decode("utf-8-sig",errors="strict")
    rows=[line for line in text.splitlines() if
          re.match(r"^foo_smart_tempo: \[[^\]\r\n]+\] Final Output: ",line)]
    stats=[line for line in text.splitlines() if line.startswith("foo_smart_tempo: [Worker Stats]")]
    return {"source":source,"console_sha256":t.digest(raw),
            "terminal_count":len(rows),"worker_record_count":len(stats),
            "terminal_rows":rows[:40],"worker_records":stats[:2],
            "complete_projection":len(rows)<=40 and len(stats)<=2}

def inspect_original_audit_contract(state, prior_run):
    # Read the exact admitted archived parser; never patch or execute it here.
    import ast
    need(type(prior_run) is int and prior_run>0,"audit source inspection identity")
    binding=load(ROOT/"input-binding.json")
    root=pathlib.Path(binding["operator_dir"])
    for name,digest in binding["operator_hashes"].items():
        need(filehash(root/name)==digest,"original operator drift")
    needle="unknown terminal form; not a hold"
    witnesses=[]
    for path in sorted((ROOT/"operator").rglob("*.py")):
        if path.stat().st_size>1_000_000:
            continue
        raw=path.read_bytes()
        if needle.encode("ascii") not in raw:
            continue
        source=raw.decode("utf-8-sig")
        tree=ast.parse(source)
        lines=source.splitlines()
        for index,line in enumerate(lines,1):
            if needle not in line:
                continue
            enclosing=[n for n in ast.walk(tree) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))
                       and n.lineno<=index<=n.end_lineno]
            fn=min(enclosing,key=lambda n:n.end_lineno-n.lineno) if enclosing else None
            if fn:
                used={n.id for n in ast.walk(fn) if isinstance(n,ast.Name)}
                defs=[]
                for node in tree.body:
                    if isinstance(node,(ast.Assign,ast.AnnAssign)):
                        targets=node.targets if isinstance(node,ast.Assign) else [node.target]
                        if any(isinstance(v,ast.Name) and v.id in used for v in targets):
                            segment=ast.get_source_segment(source,node) or ""
                            if len(segment)<=1500:
                                defs.append(segment)
                excerpt=ast.get_source_segment(source,fn) or ""
            else:
                defs=[]
                excerpt="\n".join(lines[max(0,index-12):index+11])
            witnesses.append({"path":path.relative_to(ROOT/"operator").as_posix(),
                "sha256":t.digest(raw),"error_line":index,
                "function":fn.name if fn else None,"excerpt":excerpt[:7000],
                "excerpt_complete":len(excerpt)<=7000,"referenced_definitions":defs[:8]})
    need(0<len(witnesses)<=4,"original audit refusal source not uniquely bounded")
    report={"scope":"read-only archived R6 refusal source, not a reference",
            "prior_native_run_id":prior_run,"operator_hashes":binding["operator_hashes"],
            "witnesses":witnesses}
    need(len(json.dumps(report,ensure_ascii=False))<=16000,"audit contract inspection too large")
    dump(OUT/"audit-contract.json",report)
    for name,digest in binding["operator_hashes"].items():
        need(filehash(root/name)==digest,"original operator drift after inspection")
    state.update(status="AUDIT_CONTRACT_READ_ONLY",audit_contract=report)
    dump(OUT/"state.json",state)
    print("R6_ORIGINAL_AUDIT_CONTRACT_INSPECTED=PASS",flush=True)

def inspect_resume_inventory(state,request):
    # Read-only exact original source and authenticated prior session inventory.
    # No fresh host, no archived source modification, no public content.
    import ast
    need(request.get("resume_inventory_inspection")==49125007874 and
         request.get("resume_run_id")==RESUME_RUN,"resume inspection pin")
    binding=load(ROOT/"input-binding.json")
    original_root=ROOT/"operator"
    before=tree_inventory(original_root)
    data=(ROOT/"resume-receipt.zip").read_bytes()
    need(t.digest(data)==RESUME_SHA256,"resume archive drift")
    witnesses=[]
    for path in sorted(original_root.rglob("*.py")):
        raw=path.read_bytes()
        if len(raw)>1_000_000 or b"unexpected or mixed session inventory" not in raw:
            continue
        source=raw.decode("utf-8-sig")
        tree=ast.parse(source)
        for node in ast.walk(tree):
            if not isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):
                continue
            excerpt=ast.get_source_segment(source,node) or ""
            if "unexpected or mixed session inventory" not in excerpt:
                continue
            used={n.id for n in ast.walk(node) if isinstance(n,ast.Name)}
            definitions=[]
            for n in tree.body:
                if isinstance(n,(ast.Assign,ast.AnnAssign)):
                    targets=n.targets if isinstance(n,ast.Assign) else [n.target]
                    if any(isinstance(v,ast.Name) and v.id in used for v in targets):
                        definitions.append(ast.get_source_segment(source,n) or "")
            need(len(excerpt)<=8500 and sum(map(len,definitions))<=3000,"inventory source excerpt bounds")
            witnesses.append({"path":path.relative_to(original_root).as_posix(),
                "sha256":t.digest(raw),"function":node.name,
                "excerpt":excerpt,"referenced_definitions":definitions})
    need(0<len(witnesses)<=3,"inventory refusal source not bounded")
    with t.safe_zip(data) as z:
        inventories={}
        for arch in ("x86","x64"):
            prefix="shard-00/"+arch+"/sealed/"
            items=[{"name":i.filename[len(prefix):],"size":i.file_size}
                   for i in z.infolist() if i.filename.startswith(prefix)]
            need(0<len(items)<=100,"prior seal inventory bounds")
            inventories[arch]=items
    report={"scope":"read-only archived comparator inventory contract and actual prior seal file inventory",
            "prior_native_run_id":49125007874,"prior_receipt_sha256":RESUME_SHA256,
            "witnesses":witnesses,"sealed_file_inventory":inventories}
    need(len(json.dumps(report,ensure_ascii=False))<=16000,"inventory inspection receipt bounds")
    need(tree_inventory(original_root)==before,"original operator drift")
    dump(OUT/"inventory-contract.json",report)
    state.update(status="RESUME_INVENTORY_CONTRACT_READ_ONLY",inventory_contract=report)
    dump(OUT/"state.json",state)
    print("R6_RESUME_INVENTORY_CONTRACT_INSPECTED=PASS",flush=True)

def execute():
    need(not any(os.environ.get(k) for k in ("ST_R6_VAULT_TOKEN","ST_R6_SPEC","ST_R6_RETURN_TOKEN","GH_TOKEN","GITHUB_TOKEN")),"secret present during native execution")
    state=load(OUT/"state.json")
    request=load(HERE.parents[1]/"qa"/"smart-tempo-210-reference-request.json")
    if "resume_inventory_inspection" in request:
        need("audit_contract_run_id" not in request and "diagnostic_run_id" not in request,"conflicting inventory inspection marker")
        inspect_resume_inventory(state,request)
        return
    if "audit_contract_run_id" in request:
        need("diagnostic_run_id" not in request,"conflicting audit marker")
        inspect_original_audit_contract(state,request["audit_contract_run_id"])
        return
    state["status"]="NATIVE_PILOT_STARTED"
    dump(OUT/"state.json",state)
    try:
        need(request.get("hold_compatibility")==HOLD_COMPATIBILITY,"explicit authorized hold compatibility marker required")
        activate_hold_compatibility(state)
        if "resume_run_id" in request:
            need((ROOT/"resume-receipt.zip").is_file() and request["resume_run_id"]==RESUME_RUN,"resume receipt missing")
            state["resume"]={"run_id":RESUME_RUN,"source_commit":RESUME_HEAD,"release_id":RESUME_RELEASE,"asset_id":RESUME_ASSET,"archive_sha256":RESUME_SHA256,"revalidated_shards":[],"prior_observations":560,"raw_log_rewrite":False}
            dump(OUT/"state.json",state)
        operator("release_compare.py",["verify","--package",ROOT/"original.fb2k-component"],OUT/"verify.log")
        first,fixtures=generate(0)
        files=[first/"inputs"/f["file"] for f in fixtures[:2]]
        settings={}
        styles={}
        for arch in ("x86","x64"):
            folder=OUT/"pilot"/arch/"positive"
            h=prepare(arch,folder)
            found=measure(arch,folder,files)
            styles[arch]=style_for(found,files)
            settings[arch]=(folder/"settings.json").read_bytes()
            # A separate genuine malformed synthetic input, never a simulated event.
            neg=OUT/"pilot"/arch/"negative"
            nh=prepare(arch,neg)
            need((neg/"settings.json").read_bytes()==settings[arch],"pilot settings drift")
            invalid=ROOT/("invalid-"+arch+".wav")
            invalid.write_bytes(b"R6 deliberately malformed synthetic audio\n")
            # Prime the real fresh metadata DB with a manifest-verified valid WAV.
            # The negative context command still receives only the malformed WAV.
            prime=files[0]
            need(filehash(prime)==fixtures[0]["wav_sha256"],"negative database prime identity")
            dump(neg/"database-prime.json",{"path":str(prime),"sha256":fixtures[0]["wav_sha256"]})
            events=measure(arch,neg,[invalid],negative=True)
            need(not events,"analysis error incorrectly counted as a terminal observation")
            state["pilot"][arch]={"positive":"PASS","negative":"PASS","no_write":"PASS",
                 "label_style":styles[arch],"host_version":h["host_version"],"settings_sha256":t.digest(settings[arch])}
            dump(OUT/"state.json",state)
            print("R6_NATIVE_PILOT_ARCH=PASS "+arch,flush=True)
        need(settings["x86"]==settings["x64"],"observed settings differ between architectures")
        state["status"]="NATIVE_BATCH_STARTED"
        dump(OUT/"state.json",state)
        print("R6_NATIVE_BOTH_PILOTS=PASS; ORIGINAL_BATCH_STARTED",flush=True)
        ids=set()
        for shard in range(10):
            path,fixtures=(first,load(first/"input_manifest.json")["fixtures"]) if shard==0 else generate(shard)
            need(not (ids & {f["case_id"] for f in fixtures}),"duplicate original case")
            ids.update(f["case_id"] for f in fixtures)
            files=[path/"inputs"/f["file"] for f in fixtures]
            if "resume" in state and shard<RESUME_SHARDS:
                restore_sealed_shard(shard,path,fixtures,state,settings,styles)
                continue
            template=load(path/"labels-template.json")
            for arch in ("x86","x64"):
                ev=OUT/("shard-%02d"%shard)/arch
                host=prepare(arch,ev)
                need((ev/"settings.json").read_bytes()==settings[arch],"actual settings drift")
                labels=labels_for(styles[arch],files)
                need(len(set(labels))==40,"duplicate original label")
                label_file=ev/"labels.json"
                dump(label_file,filled_template(template,fixtures,labels))
                session=path/arch
                common=["--package",ROOT/"original.fb2k-component","--manifest",path/"input_manifest.json","--session",session]
                hostargs=["--dll",host["dll"],"--host",host["exe"],"--settings",ev/"settings.json"]
                operator("release_session.py",["begin",*common,"--offline-source",*hostargs,
                         "--arch",arch,"--labels",label_file,"--host-version",host["host_version"]],ev/"begin.log")
                events=measure(arch,ev,files)
                need(len(events)==40 and set(x[0] for x in events)==set(labels),"actual native terminal inventory")
                operator("bulk_session.py",["inspect",*common,"--console",ev/"console.log"],ev/"inspect.log")
                operator("bulk_session.py",["seal",*common,*hostargs,"--console",ev/"console.log",
                         "--operator-completed-isolated-run"],ev/"seal.log")
                need((session/"bulk-final.json").is_file() and (session/"bulk-console.log").read_bytes()==(ev/"console.log").read_bytes(),"original R6 seal or raw log mismatch")
                for f in session.rglob("*"):
                    if f.is_file():
                        need(f.suffix.lower() in (".json",".log",".txt",".csv"),"unexpected session output")
                        dst=ev/"sealed"/f.relative_to(session)
                        dst.parent.mkdir(parents=True,exist_ok=True)
                        shutil.copyfile(f,dst)
                state["sealed"][arch]+=40
                state["verified_original_observations"]=sum(state["sealed"].values())
                dump(OUT/"state.json",state)
                print("R6_NATIVE_SEALED_COUNT="+str(state["verified_original_observations"]),flush=True)
            shutil.copyfile(path/"input_manifest.json",OUT/("shard-%02d"%shard)/"input_manifest.json")
            operator("bulk_session.py",["compare","--package",ROOT/"original.fb2k-component","--manifest",path/"input_manifest.json",
                     "--session-x86",path/"x86","--session-x64",path/"x64","--output",OUT/("shard-%02d-report.json"%shard)],OUT/("compare-%02d.log"%shard))
        need(len(ids)==400 and state["sealed"]=={"x86":400,"x64":400},"incomplete original matrix")
        operator("bulk_session.py",["compare-all","--package",ROOT/"original.fb2k-component","--root",ROOT/"measurements",
                 "--output",OUT/"report-400.json"],OUT/"compare-all.log",timeout=600)
        need((OUT/"report-400.json").is_file(),"original full report missing")
        verify_hold_copy(load(ROOT/"input-binding.json"),full=True)
        state.update(status="COMPLETE",report_sha256=filehash(OUT/"report-400.json"))
        dump(OUT/"state.json",state)
        print("R6_ACTUAL_NATIVE_ORIGINAL_OBSERVATIONS=800",flush=True)
    except Exception as exc:
        state["status"]="NATIVE_EXECUTION_INCOMPLETE"
        # This executes without credentials. Keep concise diagnostic text and
        # command log tails only in the authenticated draft receipt.
        trace=traceback.format_exc()
        match=re.search(r"actual subprocess failed: ([A-Za-z0-9_./-]+\.log)",str(exc))
        logs=[p for p in sorted(OUT.rglob("*.log")) if match and
              (p.relative_to(OUT).as_posix()==match.group(1) or p.name==match.group(1))]
        logs.sort(key=lambda p: p.stat().st_size>0)
        state["failure_diagnosis"]={"traceback":trace[-5000:],
            "command_log_tails":{p.relative_to(OUT).as_posix():p.read_text(encoding="utf-8-sig",errors="replace")[-3500:] for p in logs[-2:]}}
        # Include only owned-host UI diagnostics in the protected receipt.
        # This avoids a second diagnostic job if a real native step fails.
        ui={}
        for name in ("native-windows.json","preferences-tree.json"):
            for p in list(OUT.rglob(name))[-2:]:
                ui[p.relative_to(OUT).as_posix()]=p.read_text(encoding="utf-8-sig",errors="replace")[:6000]
        state["failure_diagnosis"]["native_ui"]=ui
        console=failed_audit_console(str(exc))
        if console and (OUT/console).is_file():
            try:
                raw=(OUT/console).read_bytes()
                if len(raw)<=8_000_000:
                    state["failure_diagnosis"]["audit_terminal_evidence"]=terminal_evidence(raw,console)
            except (OSError,UnicodeError):
                state["failure_diagnosis"]["audit_terminal_evidence_error"]="EXISTING_CONSOLE_READ_FAILED"
        dump(OUT/"state.json",state)
        (OUT/"private-execution-error.txt").write_text(trace,encoding="utf-8")
        print("R6_NATIVE_EXECUTION_INCOMPLETE; protected evidence will be returned",flush=True)
        raise
def deliver():
    state=load(OUT/"state.json")
    binding=load(ROOT/"input-binding.json")
    state["input_identity"]=binding["identity"]
    state["operator_hashes"]=binding["operator_hashes"]
    dump(OUT/"state.json",state)
    output=ROOT/"reference-native-results.zip"
    with zipfile.ZipFile(output,"x",zipfile.ZIP_DEFLATED) as z:
        for f in sorted(OUT.rglob("*")):
            if f.is_file():
                need(f.suffix.lower() in (".json",".log",".txt",".csv"),"private output inventory refusal")
                z.write(f,f.relative_to(OUT).as_posix())
    data=output.read_bytes()
    need(len(data)<=t.MAX_BYTES,"private output size limit")
    with t.safe_zip(data) as z:
        need("state.json" in z.namelist(),"output state absent")
    api=t.GitHub(os.environ.get("ST_R6_RETURN_TOKEN"),ROOT/"return-gh")
    prefix="repos/"+t.DEST
    tag="smart-tempo-r6-native-"+RUN
    name=output.name
    t.owner_only(api,t.DEST,False)
    need(not any(x["tag_name"]==tag for x in api.pages(prefix+"/releases?per_page=100")),"existing output draft")
    need(not api.json(prefix+"/git/matching-refs/tags/"+tag),"unexpected tag")
    summary={"run_id":RUN,"source_commit":os.environ["GITHUB_SHA"],"status":state["status"],
             "pilot":state["pilot"],"sealed":state["sealed"],"verified_original_observations":state["verified_original_observations"],
             "archive_sha256":t.digest(data),"archive_size":len(data),"report_sha256":state.get("report_sha256"),
             "scope":"original R6 native results only; incomplete is not a reference"}
    if state.get("failure_diagnosis"): summary["failure_diagnosis"]=state["failure_diagnosis"]
    if state.get("hold_compatibility"):
        summary["hold_compatibility"]=state["hold_compatibility"]
    if state.get("resume"):
        summary["resume"]=state["resume"]
    if state.get("inventory_contract"):
        summary["scope"]="private read-only original comparator inventory inspection; not native reference"
        summary["inventory_contract"]=state["inventory_contract"]
    if state.get("audit_contract"):
        summary["scope"]="private read-only original R6 parser contract inspection; not native reference"
        summary["audit_contract"]=state["audit_contract"]
    body="PRIVATE OWNER ONLY — never publish.\n"+json.dumps(summary,sort_keys=True,indent=2)
    rid=None
    try:
        created=json.loads(api.raw("--method","POST",prefix+"/releases","-f","tag_name="+tag,
              "-f","target_commitish="+os.environ["GITHUB_SHA"],"-f","name=Smart Tempo R6 native original reference (private)",
              "-f","body="+body,"-F","draft=true","-F","prerelease=false"))
        rid=created["id"]
        path=t.release_path(t.DEST,rid)
        current=api.json(path)
        need(current["draft"] is True and current["tag_name"]==tag and not current["assets"],"draft admission")
        t.denied("https://api.github.com/"+path,"application/vnd.github+json")
        t.owner_only(api,t.DEST,False)
        url="https://uploads.github.com/"+path+"/assets?name="+name
        need(current["upload_url"].split("{",1)[0]+"?name="+name==url,"upload endpoint")
        a=json.loads(api.raw("--method","POST",url,"-H","Content-Type: application/octet-stream","--input",str(output)))
        current=api.json(path)
        need(current["draft"] is True and not current.get("published_at") and len(current["assets"])==1 and
             current["assets"][0]["id"]==a["id"] and a["name"]==name and a["size"]==len(data) and
             a["digest"]=="sha256:"+t.digest(data),"private result asset identity")
        need(api.asset(t.DEST,a["id"])==data,"private result byte readback")
        t.anonymous_asset(t.DEST,rid,a)
        t.owner_only(api,t.DEST,False)
        need(not api.json(prefix+"/git/matching-refs/tags/"+tag),"unexpected public tag")
        print("R6_NATIVE_CONFIDENTIAL_RESULT_READBACK=PASS",flush=True)
    except Exception:
        if rid is not None:
            api.raw("--method","DELETE",t.release_path(t.DEST,rid))
            need(not any(x["id"]==rid for x in api.pages(prefix+"/releases?per_page=100")),"failed draft cleanup")
        raise
def diagnose():
    # Recover the actual failure from the existing confidential receipt only.
    # No new native execution, original intake, public log content, or transport test.
    import tempfile
    request=load(HERE.parents[1]/"qa"/"smart-tempo-210-reference-request.json")
    previous=str(request.get("diagnostic_run_id",""))
    need(re.fullmatch(r"[0-9]+",previous) is not None,"diagnostic run identity")
    with tempfile.TemporaryDirectory(prefix="r6-diagnosis-") as tmp:
        api=t.GitHub(os.environ.get("ST_R6_RETURN_TOKEN"),pathlib.Path(tmp))
        prefix="repos/"+t.DEST
        t.owner_only(api,t.DEST,False)
        run=api.json(prefix+"/actions/runs/"+previous)
        need(run["status"]=="completed" and run["conclusion"]=="failure" and run["head_branch"]=="qa/smart-tempo-210-r6-reference","failed native run identity")
        tag="smart-tempo-r6-native-"+previous
        releases=[r for r in api.pages(prefix+"/releases?per_page=100") if r["tag_name"]==tag]
        need(len(releases)==1,"diagnostic draft inventory")
        r=api.json(t.release_path(t.DEST,releases[0]["id"]))
        need(r["draft"] is True and not r.get("published_at") and len(r["assets"])==1,"diagnostic draft admission")
        heading,raw=r["body"].split("\n",1)
        need(heading=="PRIVATE OWNER ONLY — never publish.","diagnostic scope")
        summary=json.loads(raw,object_pairs_hook=t.unique_object)
        need(summary["status"]=="NATIVE_EXECUTION_INCOMPLETE" and summary["run_id"]==previous and summary["source_commit"]==run["head_sha"],"diagnostic receipt binding")
        a=r["assets"][0]
        need(a["name"]=="reference-native-results.zip" and a["size"]==summary["archive_size"] and a["digest"]=="sha256:"+summary["archive_sha256"],"diagnostic asset binding")
        data=api.asset(t.DEST,a["id"])
        need(len(data)==a["size"] and t.digest(data)==summary["archive_sha256"],"diagnostic bytes")
        t.anonymous_asset(t.DEST,r["id"],a)
        with t.safe_zip(data) as z:
            names=z.namelist()
            err=z.read("private-execution-error.txt").decode("utf-8-sig")
            # Execution ran without credentials, using only synthetic inputs.
            # Persist the existing traceback and a bounded tail of its failing
            # command log in the private draft metadata, not the public logs.
            trace=err[-5000:]
            logs=[n for n in names if n.endswith(".log") and not n.endswith("console.log") and not n.endswith("bulk-console.log")]
            match=re.search(r"actual subprocess failed: ([A-Za-z0-9_./-]+\.log)",err)
            selected=[n for n in logs if match and
                      (n==match.group(1) or pathlib.PurePosixPath(n).name==match.group(1))]
            if not selected:
                selected=logs
            # Historical receipts identified a basename only. Prefer nonempty
            # actual command logs and retain the full relative session path.
            selected=sorted(selected,key=lambda n:(z.getinfo(n).file_size>0,n))
            tails={n:z.read(n).decode("utf-8-sig",errors="replace")[-3500:] for n in selected[-3:]}
            diag=dict(summary.get("failure_diagnosis",{}))
            diag.update(run_id=previous,traceback=trace,command_log_tails=tails,evidence_sha256=t.digest(data))
            console=failed_audit_console(err)
            if console:
                need(console in names,"failed session console missing")
                need(z.getinfo(console).file_size<=8_000_000,"diagnostic console too large")
                diag["audit_terminal_evidence"]=terminal_evidence(z.read(console),console)
        summary["failure_diagnosis"]=diag
        body=heading+"\n"+json.dumps(summary,sort_keys=True,indent=2)
        payload=pathlib.Path(tmp)/"diagnostic-body.json"
        payload.write_text(json.dumps({"body":body},ensure_ascii=False),encoding="utf-8")
        need(len(body)<=60000,"diagnostic metadata body too large")
        api.json(t.release_path(t.DEST,r["id"]),"--method","PATCH","--input",str(payload))
        # Verify the durable GET result, not a possibly partial PATCH response.
        updated=api.json(t.release_path(t.DEST,r["id"]))
        need(updated["draft"] is True and not updated.get("published_at") and
             updated["tag_name"]==tag and len(updated["assets"])==1 and
             updated["assets"][0]["id"]==a["id"] and
             updated["assets"][0]["digest"]==a["digest"] and
             updated["assets"][0]["size"]==a["size"],"diagnostic asset readback")
        actual_heading,actual_body=updated["body"].split("\n",1)
        need(actual_heading==heading and json.loads(actual_body,object_pairs_hook=t.unique_object)==summary,
             "diagnostic metadata readback")
        t.anonymous_asset(t.DEST,r["id"],a)
        t.owner_only(api,t.DEST,False)
        print("R6_NATIVE_PRIOR_FAILURE_DIAGNOSIS_AVAILABLE=PASS",flush=True)

def cleanup():
    if not ROOT.exists(): return
    command(["pwsh","-NoProfile","-NonInteractive","-File",HOST,"-Root",ROOT,
             "-Architecture","x86","-Mode","Cleanup","-Evidence",OUT],ROOT/"cleanup.log",timeout=30)
    shutil.rmtree(ROOT)
    need(not ROOT.exists(),"native temp cleanup")
    print("R6_NATIVE_TEMP_CLEANUP=PASS",flush=True)
if __name__=="__main__":
    try:
        modes={"diagnose":diagnose,"intake":intake,"execute":execute,"return":deliver,"cleanup":cleanup}
        need(len(sys.argv)==2 and sys.argv[1] in modes,"mode")
        modes[sys.argv[1]]()
    except Exception as e:
        # No raw response, log, path, archive content, or secret in public logs.
        print("R6_NATIVE_STAGE_FAILED="+(sys.argv[1] if len(sys.argv)==2 and sys.argv[1] in ("diagnose","intake","execute","return","cleanup") else "unknown"),file=sys.stderr)
        if isinstance(e,t.Refusal):
            print(t.safe_failure(e),file=sys.stderr)
        else:
            categories=((json.JSONDecodeError,"JSON_SYNTAX"),(UnicodeError,"ENCODING"),
                        (KeyError,"MISSING_FIELD"),(TypeError,"TYPE"),(AttributeError,"ATTRIBUTE"),
                        (ValueError,"VALUE"),(RuntimeError,"VALIDATION"),(OSError,"IO"),
                        (subprocess.TimeoutExpired,"TIMEOUT"),(zipfile.BadZipFile,"ZIP"))
            print("R6_NATIVE_ERROR_CATEGORY="+next((label for cls,label in categories if isinstance(e,cls)),"OTHER"),file=sys.stderr)
        sys.exit(1)
