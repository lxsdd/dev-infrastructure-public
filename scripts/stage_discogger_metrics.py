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
for path, text in [(header, h), (probe, cpp), (host, ps)]:
    path.write_bytes(text.encode("utf-8"))
