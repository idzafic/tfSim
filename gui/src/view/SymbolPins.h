//
//  TFSimGUI - connection points (pins) of the XML symbols, so wires end exactly on the symbol terminals.
//
//  gui::Symbol gives the number of connections but not their coordinates, so the pins are read from the same
//  XML files the symbols are loaded from (res/main.xml maps a resource id to its file):
//    NConnectionsOneGroup:   <Connections><Point x y/>...</Connections>
//    OneConnectionOneGroup:  one pin per group, at the group's x, y (for example the two windings of
//                            TwoWindingTransformer at x = -20 and x = 20)
//  A pin is transformed like the symbol itself: scaled, rotated by rot (radians, y axis down) and moved to
//  the symbol position.
//
#pragma once
#include <gui/Types.h>
#include <td/String.h>
#include <mu/IApplication.h>
#include <filesystem>
#include <vector>
#include <map>
#include <fstream>
#include <iterator>
#include <cmath>
#include <cstdlib>
#include <cstring>

#ifndef TFSIM_RES_DIR
#define TFSIM_RES_DIR "res"
#endif
#ifndef TFSIM_SDK_DIR
#define TFSIM_SDK_DIR ""
#endif

class SymbolPins
{
    struct P { double x, y; };
    struct Span { const char* b; const char* e; };   //part of a text, [b, e)
    std::map<td::String, std::vector<P>> _pins;   //resource id (":gen") -> pins in symbol coordinates

    static td::String readFile(const td::String& fn)
    {
        std::ifstream f(fn.c_str(), std::ios::binary);
        if (!f)
            return td::String();
        std::vector<char> buf((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
        return buf.empty() ? td::String() : td::String(buf.data(), buf.size());
    }

    //first occurrence of pat in [b, e), nullptr if none
    static const char* findIn(const char* b, const char* e, const char* pat)
    {
        size_t m = strlen(pat);
        for (const char* p = b; p + m <= e; ++p)
            if (*p == *pat && memcmp(p, pat, m) == 0)
                return p;
        return nullptr;
    }

    //value of attribute name in a start tag
    static td::String attr(const Span& tag, const char* name)
    {
        td::String key;
        key.format(" %s=\"", name);
        const char* p = findIn(tag.b, tag.e, key.c_str());
        if (!p)
            return td::String();
        p += key.length();
        const char* q = p;
        while (q < tag.e && *q != '"')
            ++q;
        return td::String(p, (size_t) (q - p));
    }

    //all start tags <name ...> in [b, e)
    static std::vector<Span> tags(const char* b, const char* e, const char* name)
    {
        std::vector<Span> out;
        td::String open;
        open.format("<%s", name);
        const char* p = b;
        while (p && p < e)
        {
            p = findIn(p, e, open.c_str());
            if (!p)
                break;
            char c = p[open.length()];
            const char* q = findIn(p, e, ">");
            if (!q)
                break;
            if (c == ' ' || c == '>' || c == '/' || c == '\t' || c == '\n')
                out.push_back({p, q + 1});
            p = q;
        }
        return out;
    }

    static std::vector<P> parseSymbol(const td::String& xml)
    {
        std::vector<P> pins;
        const char* b = xml.c_str();
        const char* e = b + xml.length();
        std::vector<Span> sym = tags(b, e, "Symbol");
        if (sym.empty())
            return pins;
        td::String type = attr(sym[0], "type");
        if (type.compareConstStr("NConnectionsOneGroup"))
        {
            const char* cb = findIn(b, e, "<Connections");
            const char* ce = findIn(b, e, "</Connections>");
            if (cb && ce)
                for (const Span& t : tags(cb, ce, "Point"))
                    pins.push_back({atof(attr(t, "x").c_str()), atof(attr(t, "y").c_str())});
        }
        else if (type.compareConstStr("OneConnectionOneGroup"))
        {
            for (const Span& t : tags(b, e, "Group"))
                pins.push_back({atof(attr(t, "x").c_str()), atof(attr(t, "y").c_str())});
        }
        return pins;
    }

    td::String _resDir = td::String(TFSIM_RES_DIR);
    td::String _sdkDir = td::String(TFSIM_SDK_DIR);

    td::String resolve(const td::String& path) const
    {
        td::String f;
        if (path.beginsWith(":symbols/"))
            f.format("%s/symbols/%s", _resDir.c_str(), path.c_str() + 9);
        else if (path.beginsWith("Common/"))
            f.format("%s/%s", _sdkDir.c_str(), path.c_str());
        else
            f.format("%s/%s", _resDir.c_str(), path.c_str());
        return f;
    }

public:
    SymbolPins()
    {
        //installed app: the merged resource file DepRes.xml (symbols renamed to :symbols/<n>.xml);
        //-devResPath or a development build: res/main.xml of the source tree
        namespace fs = std::filesystem;
        std::error_code ec;
        td::String fn;
        fs::path rp;
        if (auto pApp = mu::IApplication::getApplication())
            rp = fs::path(pApp->getResPath().string());
        if (!rp.empty() && fs::exists(rp / "DepRes.xml", ec))
        {
            _resDir = td::String(rp);
            fn = td::String(rp / "DepRes.xml");
        }
        else
        {
            if (!rp.empty() && fs::exists(rp / "main.xml", ec))
                _resDir = td::String(rp);
            fn.format("%s/main.xml", _resDir.c_str());
        }
        td::String mainXml = readFile(fn);
        const char* t = mainXml.c_str();
        const char* end = t + mainXml.length();
        const char* b = findIn(t, end, "<Symbols");
        const char* e = findIn(t, end, "</Symbols>");
        if (!b || !e)
            return;
        for (const Span& r : tags(b, e, "Res"))
        {
            td::String id = attr(r, "id");
            td::String path = attr(r, "path");
            if (!id.isEmpty() && !path.isEmpty())
            {
                td::String key;
                key.format(":%s", id.c_str());
                _pins[key] = parseSymbol(readFile(resolve(path)));
            }
        }
    }

    static const SymbolPins& get()
    {
        static SymbolPins s_pins;
        return s_pins;
    }

    size_t count(const char* resID) const
    {
        auto it = _pins.find(td::String(resID));
        return it == _pins.end() ? 0 : it->second.size();
    }

    //pin i of symbol resID drawn at (x, y) with rotation rot and scale
    gui::Point pin(const char* resID, size_t i, double x, double y, float rot, float scale) const
    {
        auto it = _pins.find(td::String(resID));
        if (it == _pins.end() || i >= it->second.size())
            return gui::Point(x, y);
        const P& p = it->second[i];
        double c = std::cos(rot), s = std::sin(rot);
        double px = p.x * scale, py = p.y * scale;
        return gui::Point(x + px * c - py * s, y + px * s + py * c);
    }
};
