"""Exact source migration admission, no owner profile or media access."""
import pathlib, re, subprocess, sys
P = pathlib.Path("studio")
S = pathlib.Path("sdk-reference")
CURRENT = "a0f91675a22481ee6d7a5cee7abf1720f3b57899"
TREE = "a5167b11b5384e4f3e891b75878fec75a7fa7856"
OLD = "95309706b8ac4c68de5e74435a9d22bf76e1d985"
RECENT = "7a548837923498dc4dd30a15a6efb4d57bdad197"
PREDECESSOR = "c8998af0647adda4f94ed1576d406ac4f2bf9024"
SDK = "31a35947a7527826c2199491692802e3ce3d8bd7"
def require(ok, message):
    if not ok:
        raise RuntimeError(message)
def git(repo, *args):
    return subprocess.check_output(["git","-C",str(repo),*args], text=True, encoding="utf-8").strip()
def original(repo, ref, path):
    return git(repo, "show", ref+":"+path)
def identity(repo, ref, path, sha):
    require(git(repo,"rev-parse",ref+":"+path)==sha,"original blob mismatch: "+path)
require(git(P,"rev-parse","HEAD")==CURRENT and git(P,"rev-parse","HEAD^{tree}")==TREE,"candidate source/tree mismatch")
require(git(P,"rev-parse",OLD+"^{tree}")=="dc81e7e617b227fc64d062a617e379962a210ac2","historic source/tree mismatch")
require(git(P,"rev-parse",RECENT+"^{tree}")=="79b8975673cf109bd3d9e6a8eb51b76c0f1dc332","prior qualified source/tree mismatch")
parent_headers=[line for line in git(P,"cat-file","-p","HEAD").split("\n\n",1)[0].splitlines() if line.startswith("parent ")]
require(parent_headers==["parent "+PREDECESSOR],"candidate parent mismatch")
sdk_head=git(S,"rev-parse","HEAD")
sdk_root=git(S,"rev-parse","HEAD^{tree}")
sdk_entry=git(S,"ls-tree","HEAD","vendor/sdk")
sdk_tree=git(S,"rev-parse","HEAD:vendor/sdk")
print("MMS_SDK_IDENTITY HEAD="+sdk_head+" ROOT="+sdk_root+" ENTRY="+sdk_entry+" TREE="+sdk_tree,flush=True)
require(sdk_head==SDK and sdk_root=="bf1960136fe51efdb6f051150aabd960f0d0b29c","SDK commit/root mismatch")
require(sdk_entry=="040000 tree 2ba8caeb73f72633ad7f60ee5f72ed8074a0eb17\tvendor/sdk" and sdk_tree=="2ba8caeb73f72633ad7f60ee5f72ed8074a0eb17","SDK vendor tree mismatch")
paths=["src/foobar/guid.h","src/foobar/menu_settings.cpp","src/foobar/menu_preferences.cpp","src/foobar/batch_table_settings.cpp"]
def guids(text):
    return {name:re.sub(r"\s+","",value).lower() for name,value in re.findall(r"\bGUID\s+(\w+)\s*=\s*\{(.*?)\};",text,re.S)}
def cfg(text):
    return {name:guid for name,guid in re.findall(r"\bcfg_string\s+(\w+)\s*\(\s*(\w+)\s*,",text,re.S)}
count=0
cfg_count=0
for path in paths:
    old=original(P,OLD,path); new=original(P,CURRENT,path)
    old_guids=guids(old); new_guids=guids(new)
    require(old_guids and all(new_guids.get(k)==v for k,v in old_guids.items()),"historic GUID changed: "+path)
    require(len(set(new_guids.values()))==len(new_guids),"duplicate GUID: "+path)
    old_cfg=cfg(old); new_cfg=cfg(new)
    require(all(new_cfg.get(k)==v for k,v in old_cfg.items()),"historic cfg binding changed: "+path)
    count+=len(old_guids); cfg_count+=len(old_cfg)
    if path != paths[-1]:
        require(git(P,"rev-parse",RECENT+":"+path)==git(P,"rev-parse",CURRENT+":"+path),"recent qualified settings source changed: "+path)
    else:
        identity(P,RECENT,path,"1f781a34a3e9bb991f38c5ec56da21dd1ce6ba2b")
        identity(P,CURRENT,path,"5a6f79944e12ce246a660b00056ecf27b30f5e60")
        prior=original(P,RECENT,path)
        for grid in ("track","detail"):
            broken="    const std::string_view saved=g_"+grid+"_grid_layout.get().c_str();"
            fixed="    const auto stored=g_"+grid+"_grid_layout.get();\n    const std::string_view saved(stored.c_str());"
            require(prior.count(broken)==1,"unexpected predecessor lifetime expression")
            prior=prior.replace(broken,fixed,1)
        qa_start="\n#ifdef MMS_DIALOG_DISPATCH_QA\n// Runs only in the existing disposable original-foobar QA component."
        qa_end="\n#endif\n\n"
        require(new.count(qa_start)==1,"expected one guarded native regression")
        start=new.index(qa_start)
        end=new.index(qa_end,start)+len(qa_end)
        qa=new[start:end]
        require("void run_native_review_grid_settings_original_qa()" in qa and "pass<8" in qa and "Native review-grid read changed profile" in qa,"native migration regression identity missing")
        require(prior==new[:start]+new[end:],"regular settings source differs beyond the two owning-value fixes")
        print("MMS_TWO_LIFETIME_FIXES_AND_GUARDED_ORIGINAL_QA=PASS",flush=True)
require(count==15 and cfg_count==8,"historic GUID/cfg inventory not complete")
for path,sha in [
    ("fixtures/legacy-fileops/FileOps-Presets.txt","3de884a3d5291cd8bb9b111c0df57c4461b4872b"),
    ("fixtures/legacy-fileops/FileOps-Presets-Rename.txt","14ceaa907543a25f023b122f49337b45bf231326"),
    ("src/foobar/legacy_routing_profiles.h","cca806f8f6032a318b7298f5034dd468418c4707")]:
    for ref in (OLD,RECENT,CURRENT):
        identity(P,ref,path,sha)
rules_path=r'\\DJMetadataNormalizer\\ruleset.json'
for ref in (OLD,CURRENT):
    require(rules_path in original(P,ref,"src/foobar/rules_runtime.cpp"),"canonical rules path changed")
for path in ["include/djmeta/table_layout.h","src/core/table_layout.cpp","include/djmeta/review_grid_layout.h",
             "include/djmeta/workspace_defaults.h","include/djmeta/named_route_profiles.h",
             "tests/table_layout_tests.cpp","tests/workspace_defaults_tests.cpp","tests/route_profiles_tests.cpp",
             "tests/preview_window_geometry_tests.cpp"]:
    require(git(P,"rev-parse",RECENT+":"+path)==git(P,"rev-parse",CURRENT+":"+path),"previous qualified schema or original regression changed: "+path)
old_batch=original(P,OLD,paths[-1]); new_batch=original(P,CURRENT,paths[-1])
identity(P,CURRENT,paths[-1],"5a6f79944e12ce246a660b00056ecf27b30f5e60")
for seed in ("v1|0,1,2,3|150,48,48,48|15|0|0","v1|0,1,2,3,4|80,105,105,60,75|31|0|0"):
    require(seed in old_batch and ('if(saved=="'+seed+'")') in new_batch,"original default migration seed missing")
print("MMS_HISTORIC_SETTINGS_IDENTITY=PASS GUIDS="+str(count)+" CFG_BINDINGS="+str(cfg_count),flush=True)
print("MMS_ORIGINAL_LEGACY_PRESETS_AND_RULE_PATH=PASS; ORIGINAL_SCHEMA_REGRESSION_IDENTITIES=PASS",flush=True)
sdkfiles={
 "vendor/sdk/foobar2000/SDK/cfg_var.h":"7a5207b06120d2d95e1b04536392c77a18f8e6ad",
 "vendor/sdk/foobar2000/SDK/cfg_var.cpp":"a0a6ce51ce5d20692617d3cf35ddec305da09e88",
 "vendor/sdk/pfc/string-lite.h":"817250893fab872e9b2f79fd1320bece1f89a290",
 "vendor/sdk/pfc/string-lite.cpp":"44d15899edc45ee83bad1b90eaba7fcad95802e5",
 "vendor/sdk/pfc/mem_block.h":"2f8389535cb30e7eee7eef7b663b11f82b2a56e8"
}
for path,sha in sdkfiles.items():
    identity(S,SDK,path,sha)
h=original(S,SDK,"vendor/sdk/foobar2000/SDK/cfg_var.h")
c=original(S,SDK,"vendor/sdk/foobar2000/SDK/cfg_var.cpp")
sl=original(S,SDK,"vendor/sdk/pfc/string-lite.h")
sc=original(S,SDK,"vendor/sdk/pfc/string-lite.cpp")
mb=original(S,SDK,"vendor/sdk/pfc/mem_block.h")
require("pfc::string8 get();" in h and "pfc::string8 ret; get(ret); return ret;" in c and "out = m_value;" in c,"SDK cfg return semantics not established")
require("typedef stringLite string8;" in sl and "const char* c_str() const { return m_ptr; }" in sl and "mem_block m_mem;" in sl and "m_ptr = p;" in sc and "~mem_block() noexcept { clear(); }" in mb,"SDK string ownership semantics not established")
print("MMS_PINNED_SDK_OWNING_VALUE_RETURN=PASS",flush=True)
# get() produces a temporary owning string; the view outlives that full
# expression. This is a source-level lifetime proof, not an ASan/native run.
hazards=[]
for line,text in enumerate(new_batch.splitlines(),1):
    if re.search(r"\bstd::string_view\s+saved\s*=\s*g_(track|detail)_grid_layout\.get\(\)\.c_str\(\)\s*;",text):
        hazards.append(line)
for line in hazards:
    print("MMS_SETTINGS_LIFETIME_REFUSED src/foobar/batch_table_settings.cpp:"+str(line),flush=True)
require(not hazards,"saved layout refers to destroyed SDK string; native migration admission refused")
print("MMS_SETTINGS_SOURCE_MIGRATION_ADMISSION=PASS; OWNER_PROFILE_MIGRATION=NOT_RUN",flush=True)
