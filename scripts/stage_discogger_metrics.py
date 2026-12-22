"""Instrument the disposable SDK checkout only, after validating original contracts."""
from pathlib import Path
import sys

source = Path(sys.argv[1])
here = Path(__file__).parent

def read(path):
    return path.read_text(encoding="utf-8-sig")

def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError("review live QA anchors before building")
    return text.replace(old, new)

header = source / "discogs_interface.h"
h = read(header)
h = replace(h, "class DiscogsInterface\n", """#ifndef DISCOGGER_RUNNER_MEDIA_QA
#error Instrumented checkout must never be shipped
#endif
#include <atomic>
namespace qa_matrix {
inline std::atomic<bool> active{false};
inline std::atomic<unsigned> reads[3]{}, hits[3]{};
inline bool count(unsigned kind, bool hit) {
    if (active.load()) {
        ++reads[kind];
        if (hit) ++hits[kind];
    }
    return hit;
}
}
class DiscogsInterface
""")
for kind, cache, key in [(0, "releases", "lkey"), (1, "master_releases", "lkey"), (2, "artists", "artist_id")]:
    for method in (["try_get", "try_get_comp"] if kind != 2 else ["try_get"]):
        call = f"cache_{cache}->{method}({key}, result)"
        h = replace(h, call, f"qa_matrix::count({kind}, {call})")

probe = source / "tests/native-media-writer-qa.inc"
cpp = read(probe)
anchor = "void run_live_search_probe_qa() {"
cpp = replace(cpp, anchor, read(here / "discogger_live_metrics.inc") + "\n" + anchor)
anchor = '    std::string expected_release_id = "38012673";'
cpp = replace(cpp, anchor, r'''    for (const auto phase : {"begin", "end"}) {
        const auto marker = folder / (std::string("metrics-") + phase);
        if (!std::filesystem::is_regular_file(marker)) continue;
        const bool begin = std::string(phase) == "begin";
        if (qa_matrix::active.exchange(begin) == begin) throw std::runtime_error("Metrics order");
        auto tmp = marker;
        tmp += ".tmp";
        auto done = marker;
        done += ".done";
        std::ofstream report(tmp);
        if (begin) report << "START=1\n";
        else {
            unsigned k = 0;
            for (const auto name : {"RELEASE","MASTER","ARTIST"}) {
                report << name << "_HIT=" << qa_matrix::hits[k].load() << '\n'
                       << name << "_READ=" << qa_matrix::reads[k].load() << '\n';
                ++k;
            }
            const auto prior = qa_matrix::reads[0].load();
            const auto prior_hits = qa_matrix::hits[0].load();
            qa_matrix::active.store(true);
            live_cover_metrics(report);
            qa_matrix::active.store(false);
            report << "DETAIL_READ=" << qa_matrix::reads[0].load() - prior << '\n'
                   << "DETAIL_HIT=" << qa_matrix::hits[0].load() - prior_hits << '\n';
        }
        report.close();
        if (!report) throw std::runtime_error("Metrics output");
        std::filesystem::rename(tmp, done);
        return;
    }
''' + anchor)
host = source / "scripts/host-discogger-gui.ps1"
ps = read(host)
before, after = read(here / "discogger_live_metrics.ps1").split("# ENDPOINT")
anchor = "        # This query is a known exact public release;"
ps = replace(ps, anchor, before + anchor)
anchor = '        Write-Host "DISCOGGER_AUTHENTICATED_EMPTY_RESULT_$Architecture=PASS"'
ps = replace(ps, anchor, anchor + after)
# Record attempts through native worker completion. The subsequent independent
# API control cohort and image requests are deliberately outside this interval.
telemetry = source / "tests/runner-live-search-telemetry.h"
counters = replace(read(telemetry), "#include <atomic>", """#include <atomic>
#include <chrono>
namespace discogger_live_search_qa {
inline std::atomic<unsigned> api_attempts{0};
inline std::atomic<bool> timing_active{false};
inline std::chrono::steady_clock::time_point started;
inline long long worker_us = 0;
inline void start_clock() {
    api_attempts.store(0);
    worker_us = 0;
    started = std::chrono::steady_clock::now();
    timing_active.store(true);
}
inline void stop_clock() {
    if (timing_active.exchange(false))
        worker_us = std::chrono::duration_cast<std::chrono::microseconds>(
            std::chrono::steady_clock::now() - started).count();
}
}""")
fetcher = source / "fetcher.cpp"
fetch = read(fetcher)
anchor = 'f = request->run_ex(clean_url.get_ptr(), p_abort);'
assert fetch.count(anchor) == 2
fetch = fetch.replace(anchor, """if (use_api && discogger_live_search_qa::timing_active.load())
                    ++discogger_live_search_qa::api_attempts;
                """ + anchor, 1)
ui = source / "find_release_dialog.cpp"
tasks = source / "tasks.cpp"
def inject(path, name, call):
    anchor = 'discogger_live_search_qa::' + name + '.fetch_add(1);'
    return replace(read(path), anchor, 'discogger_live_search_qa::' + call + '();\n    ' + anchor)

anchor = '        << "WORKER_SUCCESS="'
cpp = replace(cpp, anchor, r'''        << "WORKER_US=" << discogger_live_search_qa::worker_us << '\n'
        << "API_GETS=" << discogger_live_search_qa::api_attempts.load() << '\n'
''' + anchor)
ps = replace(ps, "'WORKER_STARTED','WORKER_ADVANCED','WORKER_SUCCESS'", "'WORKER_US','API_GETS','WORKER_STARTED','WORKER_ADVANCED','WORKER_SUCCESS'")
click = '[DiscoggerWindowTest]::ClickButton($searchButton)'
assert ps.count(click) == 2
ps = ps.replace(click, '$firstUs=Measure-FirstRow $searchButton $releaseTree')
for marker, values in [('GUI_SEARCH', 'counts'), ('NATIVE_QUERY', 'matrixCounts')]:
    anchor = 'Write-Host "DISCOGGER_AUTHENTICATED_' + marker + '_'
    indent = ' ' * (8 if values == 'counts' else 12)
    lines = [
        '$queryIndex++',
        'if($'+values+"['WORKER_US'] -le 0 -or !$"+values+".ContainsKey('API_GETS')){throw 'Missing native time'}",
        'Write-Host ("R98_SEARCH {0} case={1} first_us={2} worker_us={3} api={4}" -f $Architecture,$queryIndex,$firstUs,$'+values+"['WORKER_US'],$"+values+"['API_GETS'])",
        anchor,
    ]
    ps = replace(ps, anchor, ('\n'+indent).join(lines))
for path, text in [(telemetry, counters), (fetcher, fetch), (ui, inject(ui, "button", "start_clock")),
                   (tasks, inject(tasks, "worker_success", "stop_clock"))]:
    path.write_bytes(text.encode("utf-8"))
for path, text in [(header, h), (probe, cpp), (host, ps)]:
    path.write_bytes(text.encode("utf-8"))
