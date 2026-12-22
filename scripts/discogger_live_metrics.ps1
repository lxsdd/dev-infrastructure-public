        function Invoke-DiscoggerMetrics([string]$phase) {
            $marker=Join-Path $dir ("metrics-"+$phase)
            $done=$marker+'.done'
            if((Test-Path -LiteralPath $marker) -or (Test-Path -LiteralPath $done)){throw 'Stale metrics'}
            [IO.File]::WriteAllText($marker,'1')
            $cmd=Start-Process -FilePath $exe -WorkingDirectory $hostDir -ArgumentList '/command:"Discogger QA live search probe"' -PassThru
            if(-not $cmd.WaitForExit(300000) -or $cmd.ExitCode -ne 0){throw 'Live metrics command failed'}
            for($i=0;$i -lt 1200;$i++){
                if(Test-Path -LiteralPath $done -PathType Leaf){break}
                if($proc.HasExited){throw 'Host exited during live measurements'}
                Start-Sleep -Milliseconds 250
            }
            if(!(Test-Path -LiteralPath $done)){throw 'Live measurement timeout'}
            Remove-Item -LiteralPath $marker
            $values=@{}
            foreach($line in (Get-Content -LiteralPath $done)){
                if($line -notmatch '^([A-Z0-9_]+)=(\d+)$'){throw 'Invalid measurement'}
                $values[$Matches[1]]=[int]$Matches[2]
            }
            return $values
        }
        function Measure-FirstRow([IntPtr]$button,[IntPtr]$tree) {
            $timer=[Diagnostics.Stopwatch]::StartNew()
            [DiscoggerWindowTest]::ClickButton($button)
            while([DiscoggerWindowTest]::TreeCount($tree) -lt 1){
                if($timer.ElapsedMilliseconds -gt 70000 -or $proc.HasExited){throw "No first tree row"}
                Start-Sleep -Milliseconds 20
            }
            return [long]($timer.Elapsed.TotalMilliseconds*1000)
        }
        $queryIndex=0
        $begin=Invoke-DiscoggerMetrics 'begin'
        if($begin['START'] -ne 1){throw 'Did not arm native counters'}
# ENDPOINT
        $metrics=Invoke-DiscoggerMetrics 'end'
        $total=0
        foreach($key in @('RELEASE','MASTER','ARTIST')){
            $hits=$metrics[$key+'_HIT']
            $reads=$metrics[$key+'_READ']
            if($null -eq $hits -or $null -eq $reads -or $hits -gt $reads){throw 'Invalid live cache evidence'}
            $total+=$reads
            Write-Host ("R98_MATRIX_CACHE {0} {1} hits={2} reads={3}" -f $Architecture,$key,$hits,$reads)
        }
        foreach($key in @('DETAIL_READ','DETAIL_HIT','COVER_38012673','COVER_37332711','COVER_36397609','COVER_36819730','COVER_35534398','LOADED','REUSE','FIRST','FETCHED','RENDERED','DISK')){
            if(!$metrics.ContainsKey($key)){throw 'Incomplete artwork evidence'}
            Write-Host ("R98_LIVE {0} {1}={2}" -f $Architecture,$key,$metrics[$key])
        }
        $passed=($metrics['DETAIL_READ'] -ge 10 -and $metrics['DETAIL_HIT'] -ge 5 -and $metrics['DETAIL_HIT'] -le $metrics['DETAIL_READ'])
        foreach($key in @('LOADED','REUSE','FETCHED','RENDERED','DISK')){
            if($metrics[$key] -ne 5){$passed=$false}
        }
        foreach($id in 38012673,37332711,36397609,36819730,35534398){
            foreach($phase in 'DETAIL','REPEAT','FETCH','RENDER','CACHED'){
                $key=$phase+'_US_'+$id
                if(!$metrics.ContainsKey($key)){$passed=$false;continue}
                Write-Host ("R98_TIME {0} {1}={2}" -f $Architecture,$key,$metrics[$key])
            }
        }
        if($queryIndex -ne 22 -or $emptyCounts['WORKER_US'] -le 0){$passed=$false}
        Write-Host ("R98_EMPTY {0} worker_us={1} api={2}" -f $Architecture,$emptyCounts['WORKER_US'],$emptyCounts['API_GETS'])
        if($passed){
            Add-Content -LiteralPath $env:GITHUB_OUTPUT -Value 'covers=pass'
            Write-Host "R98_ARTWORK_CACHE_PASS $Architecture"
        } else {Write-Host "R98_ARTWORK_CACHE_INCOMPLETE $Architecture"}
