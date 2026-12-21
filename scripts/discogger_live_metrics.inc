// Compiled only in the two disposable QA DLLs. No cover or API content in logs.
static bool live_icon_pixels(HICON icon, int required) {
    ICONINFO info{};
    if (!icon || !GetIconInfo(icon, &info)) return false;
    BITMAP bm{};
    const bool size_ok = info.hbmColor && GetObjectW(info.hbmColor, sizeof(bm), &bm) &&
        bm.bmWidth > 0 && bm.bmHeight > 0 &&
        (!required || (bm.bmWidth == required && bm.bmHeight == required));
    if (info.hbmColor) DeleteObject(info.hbmColor);
    if (info.hbmMask) DeleteObject(info.hbmMask);
    if (!size_ok) return false;
    HDC dc = CreateCompatibleDC(nullptr);
    if (!dc) return false;
    BITMAPINFO dib{};
    dib.bmiHeader.biSize = sizeof(BITMAPINFOHEADER);
    dib.bmiHeader.biWidth = 48;
    dib.bmiHeader.biHeight = -48;
    dib.bmiHeader.biPlanes = 1;
    dib.bmiHeader.biBitCount = 32;
    void* bits = nullptr;
    auto image = CreateDIBSection(dc, &dib, DIB_RGB_COLORS, &bits, nullptr, 0);
    auto old = image ? SelectObject(dc, image) : nullptr;
    bool varied = false;
    if (old && bits) {
        memset(bits, 0, 48*48*4);
        if (DrawIconEx(dc, 0, 0, icon, 48, 48, 0, nullptr, DI_NORMAL)) {
            GdiFlush();
            const auto pixels = static_cast<const DWORD*>(bits);
            for (int i = 1; i < 48*48; ++i)
                if ((pixels[i] ^ pixels[0]) & 0x00ffffff) { varied = true; break; }
        }
        SelectObject(dc, old);
    }
    if (image) DeleteObject(image);
    DeleteDC(dc);
    return varied;
}

static void live_cover_metrics(std::ostream& report) {
    fake_threaded_process_status status;
    abort_callback_dummy abort;
    unsigned loaded = 0, warm = 0, rendered = 0, disk = 0, first_hits = 0, downloaded = 0;
    Gdiplus::GdiplusStartupInput input;
    ULONG_PTR token = 0;
    if (Gdiplus::GdiplusStartup(&token, &input, nullptr) != Gdiplus::Ok) return;
    struct guard_t { ULONG_PTR t; ~guard_t(){ Gdiplus::GdiplusShutdown(t); } } guard{token};
    for (unsigned long id : {38012673ul,37332711ul,36397609ul,36819730ul,35534398ul}) {
        unsigned stage = 0;
        try {
            const auto key = encode_mr(0, id);
            auto rel = discogs_interface->get_release(key, status, abort, false, true);
            if (!rel || !rel->loaded || !rel->id.equals(std::to_string(id).c_str())) throw 1;
            ++loaded;
            stage = 1;
            auto again = discogs_interface->get_release(key, status, abort, false, true);
            if (again != rel || !again->loaded) throw 2;
            ++warm;
            stage = 2;
            if (!rel->images.get_count() || !rel->images[0]) throw 3;
            const auto url = rel->images[0]->url150;
            const std::string uri(url.c_str());
            if (uri.rfind("https://i.discogs.com/", 0) != 0 &&
                uri.rfind("https://img.discogs.com/", 0) != 0) throw 4;
            stage = 3;
            MemoryBlock image;
            if (discogs_interface->get_thumbnail_from_cache(rel,false,0,image,status,abort)) ++first_hits;
            // Independent fetch, even on a hit. Never send OAuth to the image CDN.
            discogs_interface->fetcher->fetch_url(url,"",image,abort,false);
            if (!image.get_size()) throw 5;
            ++downloaded;
            stage = 4;
            if (!ol::create_offline_subpage_folder(rel->id, art_src::alb, pfc_infinite,
                    ol::GetFrom::ArtistReleases, "", true)) throw 6;
            auto path = [&](int list) {
                auto names = ol::get_thumbnail_cache_path_filenames(rel->id, art_src::alb, list, true, pfc_infinite);
                if (!names.get_count()) throw 7;
                pfc::string8 result(names[0]);
                result << "0" << THUMB_EXTENSION;
                return result;
            };
            const auto paths = std::make_pair(path(LVSIL_NORMAL), path(LVSIL_SMALL));
            auto draw = [&](const MemoryBlock& data) {
                auto pair = MemoryBlockToTmpBitmap(paths, data);
                scoped_preview_images owner{pair};
                return live_icon_pixels(pair.first.first, 0) && live_icon_pixels(pair.second.first, 48);
            };
            stage = 5;
            if (!draw(image)) throw 8;
            ++rendered;
            stage = 6;
            MemoryBlock cached;
            if (!discogs_interface->get_thumbnail_from_cache(rel,false,0,cached,status,abort) ||
                cached.get_size() != image.get_size() ||
                memcmp(image.get_ptr(),cached.get_ptr(),image.get_size())) throw 9;
            stage = 7;
            if (!draw(cached)) throw 10;
            ++disk;
            stage = 8;
        } catch (...) { /* numeric stage only */ }
        report << "COVER_" << id << "=" << stage << '\n';
    }
    report << "LOADED=" << loaded << "\nREUSE=" << warm << "\nFIRST=" << first_hits
           << "\nFETCHED=" << downloaded << "\nRENDERED=" << rendered << "\nDISK=" << disk << '\n';
}
