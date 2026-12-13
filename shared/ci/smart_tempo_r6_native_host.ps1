#requires -Version 7.2
[CmdletBinding()]
param(
 [Parameter(Mandatory)][string]$Root,
 [Parameter(Mandatory)][ValidateSet('x86','x64')][string]$Architecture,
 [Parameter(Mandatory)][ValidateSet('Prepare','Measure','Cleanup')][string]$Mode,
 [Parameter(Mandatory)][string]$Evidence,
 [switch]$Negative
)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
if($env:GITHUB_ACTIONS -ne 'true' -or $env:GITHUB_REPOSITORY -cne 'lxsdd/dev-infrastructure-public' -or $env:GITHUB_REF -cne 'refs/heads/qa/smart-tempo-210-r6-reference'){throw 'Isolated runner only'}
$rootFull=[IO.Path]::GetFullPath($Root)
if($rootFull -cne (Join-Path $env:RUNNER_TEMP ('r6-native-'+$env:GITHUB_RUN_ID))){throw 'Unexpected runner-local root'}
if($Mode -eq 'Cleanup'){
 foreach($p in @(Get-Process foobar2000 -ErrorAction SilentlyContinue)){
   if($p.Path -and $p.Path.StartsWith($rootFull+'\',[StringComparison]::OrdinalIgnoreCase)){Stop-Process -Id $p.Id -Force -ErrorAction Stop}
 }
 exit 0
}
foreach($n in @('GH_TOKEN','GITHUB_TOKEN','ST_R6_VAULT_TOKEN','ST_R6_RETURN_TOKEN','ST_R6_SPEC')){
 if([Environment]::GetEnvironmentVariable($n,'Process')){throw 'Credentials forbidden during host execution'}
}
. (Join-Path $PSScriptRoot 'r6-pinned-installer-cache.ps1')
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -AssemblyName System.Windows.Forms
Add-Type -TypeDefinition @'
using System;
using System.Text;
using System.Collections.Generic;
using System.Runtime.InteropServices;
public static class R6NativeWindow {
 delegate bool Callback(IntPtr h,IntPtr p);
 [DllImport("user32.dll")] static extern bool EnumWindows(Callback f,IntPtr p);
 [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr h,Callback f,IntPtr p);
 [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h,out uint p);
 [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
 [DllImport("user32.dll")] public static extern bool IsWindowEnabled(IntPtr h);
 [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
 [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
 [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h,int cmd);
 public static bool FocusOwned(IntPtr h,uint pid){
  uint owner;GetWindowThreadProcessId(h,out owner);
  if(owner!=pid||!IsWindowVisible(h))return false;
  ShowWindow(h,9);SetForegroundWindow(h);
  System.Threading.Thread.Sleep(300);
  IntPtr fg=GetForegroundWindow();
  uint active;GetWindowThreadProcessId(fg,out active);
  return fg==h&&active==pid;
 }
 [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetWindowTextW(IntPtr h,StringBuilder b,int cap);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetClassNameW(IntPtr h,StringBuilder b,int cap);
 [DllImport("user32.dll")] public static extern int GetDlgCtrlID(IntPtr h);
 [DllImport("user32.dll")] static extern IntPtr SendMessageTimeoutW(IntPtr h,uint m,IntPtr w,IntPtr l,uint flags,uint timeout,out IntPtr result);
 public static IntPtr[] Windows(uint pid) {
  var a=new List<IntPtr>();EnumWindows((h,p)=>{uint owner;GetWindowThreadProcessId(h,out owner);if(owner==pid&&IsWindowVisible(h))a.Add(h);return true;},IntPtr.Zero);return a.ToArray();
 }
 public static IntPtr[] Children(IntPtr h) {
  var a=new List<IntPtr>();EnumChildWindows(h,(c,p)=>{if(IsWindowVisible(c))a.Add(c);return true;},IntPtr.Zero);return a.ToArray();
 }
 public static string Title(IntPtr h) {var b=new StringBuilder(512);GetWindowTextW(h,b,b.Capacity);return b.ToString();}
 public static string Class(IntPtr h) {var b=new StringBuilder(128);GetClassNameW(h,b,b.Capacity);return b.ToString();}
 public static long Number(IntPtr h,uint msg) {IntPtr r;if(SendMessageTimeoutW(h,msg,IntPtr.Zero,IntPtr.Zero,2,5000,out r)==IntPtr.Zero)throw new InvalidOperationException("native message timeout");return r.ToInt64();}
 public static string Text(IntPtr h) {
  long len=Number(h,0x000E);if(len<0||len>8000000)throw new InvalidOperationException("native text length");
  IntPtr b=Marshal.AllocHGlobal(checked((int)(len+1)*2));
  try {IntPtr r;if(SendMessageTimeoutW(h,0x000D,new IntPtr(len+1),b,2,5000,out r)==IntPtr.Zero)throw new InvalidOperationException("native text read");return Marshal.PtrToStringUni(b,checked((int)r.ToInt64()));}finally{Marshal.FreeHGlobal(b);}
 }
 // Standard TreeView messages operate only on opaque control-owned item
 // handles. No remote memory access, injection, or configuration writes.
 static IntPtr ControlMessage(IntPtr h,uint pid,uint message,IntPtr w,IntPtr l){
  uint owner;GetWindowThreadProcessId(h,out owner);
  if(owner!=pid||!IsWindowVisible(h)||!IsWindowEnabled(h))throw new InvalidOperationException("unexpected native control owner");
  IntPtr r;if(SendMessageTimeoutW(h,message,w,l,2,5000,out r)==IntPtr.Zero)throw new InvalidOperationException("native control message timeout");
  return r;
 }
 public static IntPtr TreeItem(IntPtr h,uint pid,int relation,IntPtr item){
  if(Class(h)!="SysTreeView32")throw new InvalidOperationException("not a native tree");
  return ControlMessage(h,pid,0x110A,new IntPtr(relation),item);
 }
 public static bool TreeSelect(IntPtr h,uint pid,IntPtr item){
  if(Class(h)!="SysTreeView32"||item==IntPtr.Zero)return false;
  ControlMessage(h,pid,0x110B,new IntPtr(9),item);
  return TreeItem(h,pid,9,IntPtr.Zero)==item;
 }
 public static void TreeExpand(IntPtr h,uint pid,IntPtr item){
  if(Class(h)!="SysTreeView32"||item==IntPtr.Zero)throw new InvalidOperationException("not a native tree item");
  ControlMessage(h,pid,0x1102,new IntPtr(2),item);
 }
 public static void TabArrow(IntPtr h,uint pid,bool right){
  if(!Class(h).EndsWith("SysTabControl32",StringComparison.Ordinal))throw new InvalidOperationException("not a native tab");
  var key=new IntPtr(right?0x27:0x25);
  ControlMessage(h,pid,0x0100,key,new IntPtr(1));
  ControlMessage(h,pid,0x0101,key,new IntPtr(unchecked((int)0xC0000001)));
 }
 public static bool Click(IntPtr h){IntPtr r;return IsWindowVisible(h)&&IsWindowEnabled(h)&&SendMessageTimeoutW(h,0x00F5,IntPtr.Zero,IntPtr.Zero,2,5000,out r)!=IntPtr.Zero;}
 public static bool Close(IntPtr h){IntPtr r;return SendMessageTimeoutW(h,0x0010,IntPtr.Zero,IntPtr.Zero,2,5000,out r)!=IntPtr.Zero;}
}
'@
function Save-Json($obj,[string]$path){
 [IO.File]::WriteAllText($path,($obj|ConvertTo-Json -Depth 20 -Compress),[Text.UTF8Encoding]::new($false))
}
function SHA([string]$path){
 $stream=[IO.File]::Open($path,[IO.FileMode]::Open,[IO.FileAccess]::Read,([IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete))
 try {return [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($stream)).ToLowerInvariant()}finally{$stream.Dispose()}
}
function Quote-Arg([string]$value){
 if($value.Contains('"') -or $value.Contains([char]0)){throw 'Invalid native argument'}
 return '"'+$value+'"'
}
$arch=if($Architecture -eq 'x86'){'Win32'}else{'x64'}
# Every positive, negative and shard observation uses a fresh portable host.
# Cache only the verified installer bytes; never inherit a terminated profile.
$evidenceFull=[IO.Path]::GetFullPath($Evidence)
$resultsRoot=Join-Path $rootFull 'results'
if(-not $evidenceFull.StartsWith($resultsRoot+'\',[StringComparison]::OrdinalIgnoreCase)){throw 'Unexpected session evidence root'}
$session=[IO.Path]::GetRelativePath($resultsRoot,$evidenceFull).Replace('\','/')
$pilotPattern='^pilot/'+$Architecture+'/(positive|negative)$'
$shardPattern='^shard-0[0-9]/'+$Architecture+'$'
if($session -cnotmatch $pilotPattern -and $session -cnotmatch $shardPattern){throw 'Unexpected native session identity'}
$target=Join-Path $rootFull ('host-'+$session.Replace('/','-'))
$exe=Join-Path $target 'foobar2000.exe'
$dll=Join-Path $target 'components/foo_smart_tempo.dll'
$statePath=Join-Path $Evidence 'host.json'
function Forward([string]$CommandLine){
 $q=Start-Process -FilePath $exe -WorkingDirectory $target -ArgumentList $CommandLine -PassThru
 try{if(-not $q.WaitForExit(20000) -or $q.ExitCode -ne 0){throw 'Native command did not complete'}}finally{if(-not $q.HasExited){Stop-Process -Id $q.Id -Force}}
}
function Windows([uint32]$id,[string]$pattern){
 return @([R6NativeWindow]::Windows($id)|Where-Object{[R6NativeWindow]::Title($_) -cmatch $pattern})
}
function Wait-Window([uint32]$id,[string]$pattern,[int]$seconds){
 $until=[DateTime]::UtcNow.AddSeconds($seconds)
 do{
  $w=@(Windows $id $pattern)
  if($w.Count -gt 1){throw 'Ambiguous native window'}
  if($w.Count -eq 1){return $w[0]}
  Start-Sleep -Milliseconds 250
 }while([DateTime]::UtcNow -lt $until)
 throw ('Required native window not observed: '+$pattern)
}
function Describe([uint32]$id){
 $list=@()
 foreach($w in [R6NativeWindow]::Windows($id)){
  $items=@()
  foreach($c in [R6NativeWindow]::Children($w)){
   try{$items+=@{id=[R6NativeWindow]::GetDlgCtrlID($c);class=[R6NativeWindow]::Class($c);text=[R6NativeWindow]::Text($c)}}catch{}
  }
  $list+=@{title=[R6NativeWindow]::Title($w);controls=$items}
 }
 return $list
}
function Button([IntPtr]$w,[string]$pattern){
 return @([R6NativeWindow]::Children($w)|Where-Object{
  [R6NativeWindow]::Class($_) -ceq 'Button' -and [R6NativeWindow]::Text($_) -cmatch $pattern
 })
}
function Select-UIA([IntPtr]$w,[string]$name,[System.Windows.Automation.ControlType]$type){
 $rootEl=[System.Windows.Automation.AutomationElement]::FromHandle($w)
 $conditions=[System.Windows.Automation.AndCondition]::new(
  [System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::NameProperty,$name),
  [System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::ControlTypeProperty,$type))
 $els=$rootEl.FindAll([System.Windows.Automation.TreeScope]::Descendants,$conditions)
 if($els.Count -ne 1){return $false}
 $p=$els[0].GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern)
 $p.Select()
 Start-Sleep -Milliseconds 500
 return $true
}
function Read-Controls([IntPtr]$w){
 $rows=@()
 foreach($c in [R6NativeWindow]::Children($w)){
  $cl=[R6NativeWindow]::Class($c)
  $id=[R6NativeWindow]::GetDlgCtrlID($c)
  if($id -le 2 -or $cl -notmatch '^(Button|Edit|ComboBox|Static|SysListView32)$'){continue}
  $txt=[R6NativeWindow]::Text($c)
  if($cl -eq 'Button'){$value=[R6NativeWindow]::Number($c,0x00F0)}
  elseif($cl -eq 'ComboBox'){$value=[R6NativeWindow]::Number($c,0x0147)}
  elseif($cl -eq 'SysListView32'){$value=[R6NativeWindow]::Number($c,0x1004)}
  else{$value=$txt}
  $rows+= [ordered]@{id=$id;class=$cl;text=$txt;value=$value}
 }
 return @($rows|Sort-Object id,class,text)
}
function Find-Preferences([uint32]$id,[int]$seconds){
 # Find the genuine settings dialog independently of its selected/expanded page.
 $until=[DateTime]::UtcNow.AddSeconds($seconds)
 do{
  $found=@()
  foreach($window in [R6NativeWindow]::Windows($id)){
   $title=[R6NativeWindow]::Title($window)
   $trees=@([R6NativeWindow]::Children($window)|Where-Object{[R6NativeWindow]::Class($_) -ceq 'SysTreeView32'})
   if($title -match '(?i)\bPreferences\b' -and $trees.Count -eq 1){$found+= $window}
  }
  if($found.Count -gt 1){throw 'Ambiguous original preferences window'}
  if($found.Count -eq 1){return $found[0]}
  Start-Sleep -Milliseconds 250
 }while([DateTime]::UtcNow -lt $until)
 return [IntPtr]::Zero
}
function Select-TempoTree([IntPtr]$w,[uint32]$id){
 # The actual Win32 dialog has a SysTreeView32 with no UIA TreeItems.
 # Navigate its standard opaque handles, identify the Tools page by its
 # observed window title, then select only its genuine Smart Tempo child.
 $tree=@([R6NativeWindow]::Children($w)|Where-Object{[R6NativeWindow]::Class($_) -ceq 'SysTreeView32'})
 if($tree.Count -ne 1){throw 'Original preferences tree ambiguous'}
 $h=$tree[0]
 $inventory=[Collections.Generic.List[object]]::new()
 $seen=[Collections.Generic.HashSet[IntPtr]]::new()
 $item=[R6NativeWindow]::TreeItem($h,$id,0,[IntPtr]::Zero)
 $tools=[IntPtr]::Zero
 while($item -ne [IntPtr]::Zero){
  if(-not $seen.Add($item) -or $seen.Count -gt 100){throw 'Native root traversal bound'}
  if(-not [R6NativeWindow]::TreeSelect($h,$id,$item)){throw 'Native root selection failed'}
  Start-Sleep -Milliseconds 250
  $title=[R6NativeWindow]::Title($w)
  $inventory.Add(@{level=0;title=$title})
  Save-Json @($inventory.ToArray()) (Join-Path $Evidence 'preferences-tree.json')
  if($title -ceq 'Preferences: Tools'){$tools=$item;break}
  $item=[R6NativeWindow]::TreeItem($h,$id,1,$item)
 }
 if($tools -eq [IntPtr]::Zero){throw 'Native Tools page not observed'}
 [R6NativeWindow]::TreeExpand($h,$id,$tools)
 $item=[R6NativeWindow]::TreeItem($h,$id,4,$tools)
 while($item -ne [IntPtr]::Zero){
  if(-not $seen.Add($item) -or $seen.Count -gt 200){throw 'Native Tools traversal bound'}
  if(-not [R6NativeWindow]::TreeSelect($h,$id,$item)){throw 'Native Tools child selection failed'}
  Start-Sleep -Milliseconds 300
  $title=[R6NativeWindow]::Title($w)
  $inventory.Add(@{level=1;title=$title})
  Save-Json @($inventory.ToArray()) (Join-Path $Evidence 'preferences-tree.json')
  if($title -ceq 'Preferences: Smart Tempo'){return}
  $item=[R6NativeWindow]::TreeItem($h,$id,1,$item)
 }
 throw 'Smart Tempo page absent from native Tools children'
}
function Select-TempoTab([IntPtr]$w,[uint32]$id,[int]$index){
 if([R6NativeWindow]::Title($w) -cne 'Preferences: Smart Tempo'){throw 'Unexpected preferences page'}
 $tabs=@([R6NativeWindow]::Children($w)|Where-Object{[R6NativeWindow]::Class($_) -match '^(?:ATL:)?SysTabControl32$'})
 if($tabs.Count -ne 1 -or [R6NativeWindow]::Number($tabs[0],0x1304) -ne 3){throw 'Original three settings tabs not observed'}
 $h=$tabs[0]
 for($i=0;$i -lt 3;$i++){
  $current=[R6NativeWindow]::Number($h,0x130B)
  if($current -eq $index){return}
  if($current -lt 0 -or $current -gt 2){throw 'Invalid native tab selection'}
  [R6NativeWindow]::TabArrow($h,$id,($current -lt $index))
  Start-Sleep -Milliseconds 350
 }
 if([R6NativeWindow]::Number($h,0x130B) -ne $index){throw 'Native settings tab selection failed'}
}
function Get-Settings([uint32]$id){
 # Use the actual host's full File/Preferences menu command. Prefer a
 # uniquely observed existing settings dialog; don't toggle it closed.
 $w=Find-Preferences $id 1
 if($w -eq [IntPtr]::Zero){
  Forward '/show'
  Forward '/command:"File/Preferences"'
  $w=Find-Preferences $id 10
 }
 if($w -eq [IntPtr]::Zero){
  Forward '/command:Preferences'
  $w=Find-Preferences $id 5
 }
 if($w -eq [IntPtr]::Zero){
  $main=(Get-Process -Id $id).MainWindowHandle
  if($main -eq [IntPtr]::Zero -or -not [R6NativeWindow]::FocusOwned($main,$id)){throw 'Cannot focus isolated original host for preferences'}
  [Windows.Forms.SendKeys]::SendWait('^p')
  $w=Find-Preferences $id 15
 }
 if($w -eq [IntPtr]::Zero){throw 'Original preferences dialog not observed via full menu, leaf or native shortcut'}
 Select-TempoTree $w $id
 $tabs=@()
 Select-TempoTab $w $id 0
 $auto=@(Button $w '^(?:Write tags automatically|Automatically write tags|Automatically update BPM tags)$')
 if($auto.Count -ne 1 -or [R6NativeWindow]::Number($auto[0],0x00F0) -ne 0){throw 'Original automatic tag writing is not observably OFF'}
 $tabs+= [ordered]@{page='Tagging';controls=@(Read-Controls $w)}
 Select-TempoTab $w $id 1
 $tabs+= [ordered]@{page='Algorithm';controls=@(Read-Controls $w)}
 Select-TempoTab $w $id 2
 $tabs+= [ordered]@{page='Genre Rules';controls=@(Read-Controls $w)}
 if(($tabs[0].controls|ConvertTo-Json -Depth 8 -Compress) -ceq ($tabs[1].controls|ConvertTo-Json -Depth 8 -Compress) -or ($tabs[1].controls|ConvertTo-Json -Depth 8 -Compress) -ceq ($tabs[2].controls|ConvertTo-Json -Depth 8 -Compress)){throw 'Native settings pages did not change'}
 $cancel=@(Button $w '^Cancel$')
 if($cancel.Count -ne 1 -or -not [R6NativeWindow]::Click($cancel[0])){throw 'Preferences cancel not available'}
 return [ordered]@{auto_write=$false;pages=$tabs}
}
function Snapshot-Database{
 $files=@(Get-ChildItem -LiteralPath $target -Recurse -File|Where-Object{$_.Name -match '^(metadb(?:[^\\/]*)\.sqlite(?:-wal|-shm)?|database\.dat)$'}|Sort-Object FullName)
 if($files.Count -eq 0){throw 'No actual metadata database to verify'}
 return @($files|ForEach-Object{[ordered]@{path=[IO.Path]::GetRelativePath($target,$_.FullName);size=$_.Length;sha256=(SHA $_.FullName)}})
}
function Find-Console([uint32]$id,[int]$seconds){
 $until=[DateTime]::UtcNow.AddSeconds($seconds)
 do{
  $windows=@(Windows $id '^(?:foobar2000\s*[-:]\s*)?Console(?:\s*[-:]\s*foobar2000(?:\s+v[0-9.]+)?)?$')
  if($windows.Count -gt 1){throw 'Ambiguous original console window'}
  if($windows.Count -eq 1){return $windows[0]}
  Start-Sleep -Milliseconds 250
 }while([DateTime]::UtcNow -lt $until)
 return [IntPtr]::Zero
}
function Invoke-ObservedConsoleMenu([uint32]$id){
 # Only the documented View menu and an actually observed Console item
 # of the isolated original host are eligible. No blind menu selection.
 $main=(Get-Process -Id $id).MainWindowHandle
 if($main -eq [IntPtr]::Zero -or -not [R6NativeWindow]::FocusOwned($main,$id)){return $false}
 [Windows.Forms.SendKeys]::SendWait('%v')
 Start-Sleep -Milliseconds 500
 $rootEl=[System.Windows.Automation.AutomationElement]::RootElement
 $owner=[System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::ProcessIdProperty,[int]$id)
 $kind=[System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::ControlTypeProperty,[System.Windows.Automation.ControlType]::MenuItem)
 $cond=[System.Windows.Automation.AndCondition]::new($owner,$kind)
 $menus=$rootEl.FindAll([System.Windows.Automation.TreeScope]::Descendants,$cond)
 $inventory=@(foreach($m in $menus){$m.Current.Name})
 Save-Json $inventory (Join-Path $Evidence 'console-menu.json')
 $matches=@($menus|Where-Object{($_.Current.Name -replace '&','' -replace '\t.*$','') -ceq 'Console' -and $_.Current.IsEnabled -and -not $_.Current.IsOffscreen})
 if($matches.Count -ne 1){return $false}
 $invoke=$null
 if(-not $matches[0].TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern,[ref]$invoke)){return $false}
 $invoke.Invoke()
 return $true
}
function Console-Text([uint32]$id){
 $w=Find-Console $id 1
 $attempts=[Collections.Generic.List[object]]::new()
 # foobar2000's command-line guide explicitly documents /command:Console.
 # Check the result before attempting another command, to avoid toggling.
 foreach($command in @('/command:Console','/command:"View/Console"')){
  if($w -ne [IntPtr]::Zero){break}
  Forward $command
  $w=Find-Console $id 5
  $attempts.Add(@{command=$command;found=($w -ne [IntPtr]::Zero);windows=@(Describe $id)})
  Save-Json @($attempts.ToArray()) (Join-Path $Evidence 'console-open.json')
 }
 if($w -eq [IntPtr]::Zero){
  $invoked=Invoke-ObservedConsoleMenu $id
  $w=Find-Console $id 8
  $attempts.Add(@{command='observed View/Console menu';invoked=$invoked;found=($w -ne [IntPtr]::Zero);windows=@(Describe $id)})
  Save-Json @($attempts.ToArray()) (Join-Path $Evidence 'console-open.json')
 }
 if($w -eq [IntPtr]::Zero){throw 'Original console not observed after documented command and actual menu discovery'}
 $copy=@(Button $w '^&?Copy(?: all)?(?: to clipboard)?$')
 if($copy.Count -eq 1){
  [Windows.Forms.Clipboard]::SetText('R6_NATIVE_CLIPBOARD_SENTINEL')
  if(-not [R6NativeWindow]::Click($copy[0])){throw 'Console copy failed'}
  Start-Sleep -Milliseconds 300
  $text=[Windows.Forms.Clipboard]::GetText()
  if($text -and $text -cne 'R6_NATIVE_CLIPBOARD_SENTINEL'){return $text}
 }
 # A native Console can exist while its Edit child is temporarily not visible.
 # Restore only this owned, enabled console and retry its actual text export.
 # Never clear the log, synthesize output or accept an ambiguous text control.
 for($attempt=0;$attempt -lt 9;$attempt++){
  $w=Find-Console $id 1
  if($w -eq [IntPtr]::Zero){throw 'Original console disappeared during export'}
  $edits=@([R6NativeWindow]::Children($w)|Where-Object{[R6NativeWindow]::Class($_) -match '^(Edit|RichEdit|RICHEDIT|ATL:Edit)'})
  if($edits.Count -gt 1){throw 'Ambiguous native console text controls'}
  if($edits.Count -eq 1){
   $text=[R6NativeWindow]::Text($edits[0])
   if($text){
    if($attempt -gt 0){Save-Json @{attempts=$attempt+1;recovered=$true;mode='owned-console-edit'} (Join-Path $Evidence 'console-recovery.json')}
    return [string]$text
   }
  }
  if($attempt -eq 0 -and [R6NativeWindow]::IsWindowEnabled($w)){
   $null=[R6NativeWindow]::FocusOwned($w,$id)
  }
  Start-Sleep -Seconds 1
 }
 Save-Json @{attempts=9;recovered=$false;windows=@(Describe $id)} (Join-Path $Evidence 'console-recovery.json')
 throw 'Full native console export unavailable after bounded owned-console recovery'
}
# The original x64 host has emitted a full Worker Stats record and all
# Final Output lines without leaving a results dialog visible. Establish
# terminality from independent real observations, never a timeout alone.
function Get-ConsoleTerminalProof([uint32]$id,[string[]]$inputs){
 $main=@(Windows $id '^foobar2000 v2\.26\.1(?: x64)?$')
 $consoleWindow=Find-Console $id 1
 $visible=@([R6NativeWindow]::Windows($id))
 if($main.Count -ne 1 -or $consoleWindow -eq [IntPtr]::Zero -or $visible.Count -ne 2 -or
    $main[0] -eq $consoleWindow -or -not [R6NativeWindow]::IsWindowEnabled($main[0]) -or
    -not [R6NativeWindow]::IsWindowEnabled($consoleWindow)){return $null}
 $text=Console-Text $id
 $events=[regex]::Matches($text,'(?m)^foo_smart_tempo: \[([^\]\r\n]+)\] Final Output: [^\r\n]+')
 $stats=[regex]::Matches($text,'(?m)^foo_smart_tempo: \[Worker Stats\] tracks=([1-9][0-9]*) [^\r\n]+')
 if($events.Count -ne $inputs.Count -or $stats.Count -ne 1 -or
    $stats[0].Groups[1].Value -cne ([string]$inputs.Count) -or
    $stats[0].Index -le $events[$events.Count-1].Index){return $null}
 $expected=@($inputs|ForEach-Object{[IO.Path]::GetFileName($_)}|Sort-Object -CaseSensitive)
 $actual=@($events|ForEach-Object{$_.Groups[1].Value}|Sort-Object -CaseSensitive)
 if(@($expected|Sort-Object -Unique).Count -ne $inputs.Count -or
    ($expected|ConvertTo-Json -Compress) -cne ($actual|ConvertTo-Json -Compress)){return $null}
 return [ordered]@{console=$text;worker_count=$inputs.Count;labels=$actual;main_enabled=$true;visible_windows=2}
}
if($Mode -eq 'Prepare'){
 if(@(Get-Process foobar2000 -ErrorAction SilentlyContinue).Count -ne 0){throw 'Unrelated or stale foobar process'}
 if(Test-Path -LiteralPath $target){throw 'Existing disposable session host refused'}
 if(-not (Test-Path -LiteralPath $target)){
  $filename=if($arch -eq 'Win32'){'foobar2000_v2.26.1.exe'}else{'foobar2000-x64_v2.26.1.exe'}
  $hash=if($arch -eq 'Win32'){'849BC4424326DA81049746E9A2255A3A707E56B76CC69ED11714ED23C69ECE52'}else{'72FE15A88B085EE4E49D68114E2BB9655000C2E0FDF40DCC128BBEF8BCAF3600'}
  $installer=Get-FoobarPinnedInstaller -Architecture $arch -Version '2.26.1' -Url ('https://www.foobar2000.org/files/'+$filename) -Sha256 $hash -CacheRoot $rootFull -MirrorUrl ('https://github.com/lxsdd/dev-infrastructure-public/releases/download/foobar-ci-upstream-v2.26.1/'+$filename)
  $i=Start-Process -FilePath $installer -ArgumentList @('/S',"/D=$target") -Wait -PassThru
  if($i.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $exe)){throw 'Pinned portable host installation failed'}
  New-Item -ItemType File -Force -Path (Join-Path $target 'portable_mode_enabled')|Out-Null
  New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dll)|Out-Null
  Copy-Item -LiteralPath (Join-Path $rootFull ('dll/'+$Architecture+'/foo_smart_tempo.dll')) -Destination $dll
 }
 $expected=SHA (Join-Path $rootFull ('dll/'+$Architecture+'/foo_smart_tempo.dll'))
 if((SHA $dll) -cne $expected){throw 'Installed original DLL identity mismatch'}
 $proc=Start-Process -FilePath $exe -WorkingDirectory $target -PassThru
 try{
  $loaded=$false
  for($i=0;$i -lt 60;$i++){
   Start-Sleep -Milliseconds 500
   $proc.Refresh()
   if($proc.HasExited){throw 'Original host exited'}
   try{
    $modules=@((Get-Process -Id $proc.Id).Modules|Where-Object{$_.ModuleName -ieq 'foo_smart_tempo.dll' -and $_.FileName -ieq $dll})
    if($modules.Count -eq 1){$loaded=$true;break}
   }catch{}
  }
  if(-not $loaded){throw 'Original component not loaded'}
  # Wait for the default UI to become responsive after module admission.
  # A fresh portable host may display its genuine first-start layout dialog.
  # Only the exact layout dialog's own OK is eligible; no component config is changed.
  Start-Sleep -Seconds 3
  $firstRun=@(Windows $proc.Id '^Quick Appearance Setup$')
  if($firstRun.Count -gt 1){throw 'Ambiguous first-start layout dialog'}
  if($firstRun.Count -eq 1){
   $ok=@(Button $firstRun[0] '^&?OK$')
   if($ok.Count -ne 1 -or -not [R6NativeWindow]::Click($ok[0])){throw 'Default disposable layout confirmation unavailable'}
   Start-Sleep -Seconds 2
  }
  $settings=Get-Settings $proc.Id
  Save-Json $settings (Join-Path $Evidence 'settings.json')
  $version=(Get-Item -LiteralPath $exe).VersionInfo.ProductVersion
  Save-Json ([ordered]@{pid=$proc.Id;exe=$exe;dll=$dll;host_version=$version;component_sha256=$expected;no_auto_write=$true}) $statePath
 }catch{
  Save-Json @(Describe $proc.Id) (Join-Path $Evidence 'native-windows.json')
  Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
  throw
 }
 exit 0
}
$state=Get-Content -LiteralPath $statePath -Raw|ConvertFrom-Json
$proc=Get-Process -Id $state.pid
if($proc.Path -ine $exe -or (SHA $dll) -cne $state.component_sha256){throw 'Host session identity changed'}
try{
 $files=@(Get-Content -LiteralPath (Join-Path $Evidence 'input-paths.json') -Raw|ConvertFrom-Json)
 if($files.Count -lt 1 -or $files.Count -gt 40){throw 'Unexpected synthetic input count'}
 foreach($f in $files){if(-not [IO.Path]::GetFullPath($f).StartsWith($rootFull+'\',[StringComparison]::OrdinalIgnoreCase) -or -not (Test-Path -LiteralPath $f -PathType Leaf)){throw 'Non-isolated input refused'}}
 # A fresh negative host needs real metadata before the malformed-only command.
 # Load one independently verified valid fixture, never the malformed input.
 $prime=$null
 if($Negative){
  $seed=Get-Content -LiteralPath (Join-Path $Evidence 'database-prime.json') -Raw|ConvertFrom-Json
  $prime=[IO.Path]::GetFullPath([string]$seed.path)
  $inputRoot=Join-Path $rootFull 'measurements\shard-00\inputs'
  if([IO.Path]::GetDirectoryName($prime) -ine $inputRoot -or [IO.Path]::GetFileName($prime) -cnotmatch '^fixture_[0-9]{3}\.wav$' -or $seed.sha256 -cnotmatch '^[a-f0-9]{64}$' -or -not (Test-Path -LiteralPath $prime -PathType Leaf) -or (SHA $prime) -cne $seed.sha256 -or $files -icontains $prime){throw 'Invalid negative database prime'}
 }
 $protectedFiles=@($files)
 if($Negative){$protectedFiles+=@($prime)}
 $before=@($protectedFiles|ForEach-Object{[ordered]@{file=$_;hash=(SHA $_);mtime=(Get-Item -LiteralPath $_).LastWriteTimeUtc.Ticks}})
 $fileArgs=($files|ForEach-Object{Quote-Arg $_}) -join ' '
 $addArgs=if($Negative){Quote-Arg $prime}else{$fileArgs}
 Forward ('/add /immediate '+$addArgs)
 Start-Sleep -Seconds 3
 $dbBefore=@(Snapshot-Database)
 $prior=Console-Text $proc.Id
 if($prior -match 'foo_smart_tempo: \[[^\r\n]+\] Final Output:'){throw 'Non-fresh native console'}
 # The command is the original analysis-only context command. Never invoke Update files.
 Forward ('/context_command:"Smart Tempo Analysis" '+$fileArgs)
 $deadline=[DateTime]::UtcNow.AddMinutes(7)
 $completed=$false
 $errorObserved=$false
 $terminalMode='none'
 $stableProof=$null
 $stableSince=[DateTime]::MinValue
 $lastTerminalProbe=[DateTime]::MinValue
 $unexpectedResultTitle=$false
 $observedTitles=[Collections.Generic.HashSet[string]]::new([StringComparer]::Ordinal)
 do{
  $proc.Refresh()
  if($proc.HasExited){throw 'Original host exited during analysis'}
  # Original 2.1.0 uses a dynamic count/duration suffix on the terminal dialog.
  $resultTitlePattern='^Smart Tempo Analysis Results(?: - Scanned ([1-9][0-9]*) tracks? in [0-9]{2}:[0-5][0-9]:[0-5][0-9])?$'
  foreach($window in [R6NativeWindow]::Windows($proc.Id)){
   $title=[R6NativeWindow]::Title($window)
   if($observedTitles.Count -lt 64){$null=$observedTitles.Add($title)}
   if($title -match 'Smart Tempo Analysis Results' -and $title -cnotmatch $resultTitlePattern){$unexpectedResultTitle=$true}
  }
  $results=@(Windows $proc.Id $resultTitlePattern)
  if($results.Count -gt 1){throw 'Ambiguous result dialog'}
  if($results.Count -eq 1){
   $resultTitle=[R6NativeWindow]::Title($results[0])
   $titleMatch=[regex]::Match($resultTitle,$resultTitlePattern)
   if(-not $titleMatch.Success){throw 'Original result dialog title changed'}
   if($titleMatch.Groups[1].Success -and $titleMatch.Groups[1].Value -cne ([string]$files.Count)){throw 'Original result dialog input count mismatch'}
   $cancel=@(Button $results[0] '^Cancel$')
   $update=@(Button $results[0] '^&?Update files$')
   if($cancel.Count -ne 1 -or $update.Count -ne 1){throw 'Original result no-write controls not identified'}
   if(-not [R6NativeWindow]::Click($cancel[0])){throw 'Cancel-only result action failed'}
   $completed=$true
   $terminalMode='cancelled_result_dialog'
   break
  }
  if($Negative){
   foreach($w in [R6NativeWindow]::Windows($proc.Id)){
    $title=[R6NativeWindow]::Title($w)
    if($title -match '(?i)error|failed|unsupported|invalid'){
     $errorObserved=$true
     if(-not [R6NativeWindow]::Close($w)){throw 'Negative error dialog close failed'}
     break
    }
   }
   if($errorObserved){break}
  }
  if(-not $Negative -and $Architecture -eq 'x64' -and -not $unexpectedResultTitle -and
     ([DateTime]::UtcNow-$lastTerminalProbe).TotalSeconds -ge 2){
   $lastTerminalProbe=[DateTime]::UtcNow
   $proof=Get-ConsoleTerminalProof $proc.Id $files
   if($null -eq $proof){$stableProof=$null;$stableSince=[DateTime]::MinValue}
   elseif($null -eq $stableProof -or $proof.console -cne $stableProof.console){
    $stableProof=$proof
    $stableSince=[DateTime]::UtcNow
   }elseif(([DateTime]::UtcNow-$stableSince).TotalSeconds -ge 6){
    $completed=$true
    $terminalMode='stable_original_worker_terminal_without_dialog'
    break
   }
  }
  Start-Sleep -Milliseconds 500
 }while([DateTime]::UtcNow -lt $deadline)
 $console=Console-Text $proc.Id
 if($terminalMode -eq 'stable_original_worker_terminal_without_dialog'){
  $proof=Get-ConsoleTerminalProof $proc.Id $files
  if($null -eq $proof -or $proof.console -cne $stableProof.console -or $console -cne $stableProof.console){throw 'Original worker terminal proof changed'}
 }
 Save-Json ([ordered]@{mode=$terminalMode;observed_titles=@($observedTitles|Sort-Object);unexpected_result_title=$unexpectedResultTitle;stable_worker_proof=($terminalMode -eq 'stable_original_worker_terminal_without_dialog');worker_count=if($terminalMode -eq 'stable_original_worker_terminal_without_dialog'){$stableProof.worker_count}else{0}}) (Join-Path $Evidence 'terminal-proof.json')
 [IO.File]::WriteAllText((Join-Path $Evidence 'console.log'),$console,[Text.UTF8Encoding]::new($false))
 $count=[regex]::Matches($console,'(?m)^foo_smart_tempo: \[[^\]\r\n]+\] Final Output: ').Count
 if($Negative){
  $errorObserved=$errorObserved -or ($console -match '(?im)invalid|unsupported|corrupt|failed|could not|unable|error')
  if($count -ne 0 -or -not $errorObserved){throw 'Actual negative analysis-error control not proven'}
 }else{
  if(-not $completed -or $count -ne $files.Count){throw 'Actual original terminality or results dialog not proven'}
 }
 $after=@($protectedFiles|ForEach-Object{[ordered]@{file=$_;hash=(SHA $_);mtime=(Get-Item -LiteralPath $_).LastWriteTimeUtc.Ticks}})
 $dbAfter=@(Snapshot-Database)
 Save-Json ([ordered]@{files_before=$before;files_after=$after;metadata_db_before=$dbBefore;metadata_db_after=$dbAfter}) (Join-Path $Evidence 'no-write.json')
 if(($before|ConvertTo-Json -Depth 8 -Compress) -cne ($after|ConvertTo-Json -Depth 8 -Compress)){throw 'Synthetic media changed'}
 if(($dbBefore|ConvertTo-Json -Depth 8 -Compress) -cne ($dbAfter|ConvertTo-Json -Depth 8 -Compress)){throw 'Metadata database changed during actual analysis'}
 Save-Json ([ordered]@{native_result=$true;no_write=$true;terminal_count=$count;negative=[bool]$Negative;error_observed=$errorObserved}) (Join-Path $Evidence 'host-result.json')
}catch{
 try{Save-Json @(Describe $proc.Id) (Join-Path $Evidence 'native-windows.json')}catch{}
 throw
}finally{
 try{if(-not $proc.HasExited){Stop-Process -Id $proc.Id -Force -ErrorAction Stop}}catch{}
}
