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
            Write-Host ("R97_MATRIX_CACHE {0} {1} hits={2} reads={3}" -f $Architecture,$key,$hits,$reads)
        }
        foreach($key in @('DETAIL_READ','DETAIL_HIT','COVER_38012673','COVER_37332711','COVER_36397609','COVER_36819730','COVER_35534398','LOADED','REUSE','FIRST','FETCHED','RENDERED','DISK')){
            if(!$metrics.ContainsKey($key)){throw 'Incomplete artwork evidence'}
            Write-Host ("R97_LIVE {0} {1}={2}" -f $Architecture,$key,$metrics[$key])
        }
        $passed=($metrics['DETAIL_READ'] -ge 10 -and $metrics['DETAIL_HIT'] -ge 5 -and $metrics['DETAIL_HIT'] -le $metrics['DETAIL_READ'])
        foreach($key in @('LOADED','REUSE','FETCHED','RENDERED','DISK')){
            if($metrics[$key] -ne 5){$passed=$false}
        }
        if($passed){
            Add-Content -LiteralPath $env:GITHUB_OUTPUT -Value 'covers=pass'
            Write-Host "R97_ARTWORK_CACHE_PASS $Architecture"
        } else {Write-Host "R97_ARTWORK_CACHE_INCOMPLETE $Architecture"}
