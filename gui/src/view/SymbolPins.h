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
#include <string>
#include <vector>
#include <map>
#include <fstream>
#include <sstream>
#include <cmath>
#include <cstdlib>

#ifndef TFSIM_RES_DIR
#define TFSIM_RES_DIR "res"
#endif
#ifndef TFSIM_SDK_DIR
#define TFSIM_SDK_DIR ""
#endif

class SymbolPins
{
    struct P { double x, y; };
    std::map<std::string, std::vector<P>> _pins;   //resource id (":gen") -> pins in symbol coordinates

    static std::string readFile(const std::string& fn)
    {
        std::ifstream f(fn);
        if (!f)
            return std::string();
        std::stringstream ss;
        ss << f.rdbuf();
        return ss.str();
    }

    static std::string attr(const std::string& tag, const char* name)
    {
        std::string key = std::string(" ") + name + "=\"";
        size_t p = tag.find(key);
        if (p == std::string::npos)
            return std::string();
        p += key.size();
        size_t e = tag.find('"', p);
        return tag.substr(p, e == std::string::npos ? std::string::npos : e - p);
    }

    //all start tags <name ...> in [b, e)
    static std::vector<std::string> tags(const std::string& s, const char* name, size_t b = 0, size_t e = std::string::npos)
    {
        std::vector<std::string> out;
        std::string open = std::string("<") + name;
        size_t p = b;
        while (true)
        {
            p = s.find(open, p);
            if (p == std::string::npos || p >= e)
                break;
            char c = s[p + open.size()];
            size_t q = s.find('>', p);
            if (q == std::string::npos)
                break;
            if (c == ' ' || c == '>' || c == '/' || c == '\t' || c == '\n')
                out.push_back(s.substr(p, q - p + 1));
            p = q;
        }
        return out;
    }

    static std::vector<P> parseSymbol(const std::string& xml)
    {
        std::vector<P> pins;
        std::vector<std::string> sym = tags(xml, "Symbol");
        if (sym.empty())
            return pins;
        std::string type = attr(sym[0], "type");
        if (type == "NConnectionsOneGroup")
        {
            size_t b = xml.find("<Connections");
            size_t e = xml.find("</Connections>");
            if (b != std::string::npos && e != std::string::npos)
                for (const std::string& t : tags(xml, "Point", b, e))
                    pins.push_back({atof(attr(t, "x").c_str()), atof(attr(t, "y").c_str())});
        }
        else if (type == "OneConnectionOneGroup")
        {
            for (const std::string& t : tags(xml, "Group"))
                pins.push_back({atof(attr(t, "x").c_str()), atof(attr(t, "y").c_str())});
        }
        return pins;
    }

    static std::string resolve(const std::string& path)
    {
        if (path.rfind(":symbols/", 0) == 0)
            return std::string(TFSIM_RES_DIR) + "/symbols/" + path.substr(9);
        if (path.rfind("Common/", 0) == 0)
            return std::string(TFSIM_SDK_DIR) + "/" + path;
        return std::string(TFSIM_RES_DIR) + "/" + path;
    }

public:
    SymbolPins()
    {
        std::string mainXml = readFile(std::string(TFSIM_RES_DIR) + "/main.xml");
        size_t b = mainXml.find("<Symbols");
        size_t e = mainXml.find("</Symbols>");
        if (b == std::string::npos || e == std::string::npos)
            return;
        for (const std::string& t : tags(mainXml, "Res", b, e))
        {
            std::string id = attr(t, "id");
            std::string path = attr(t, "path");
            if (!id.empty() && !path.empty())
                _pins[":" + id] = parseSymbol(readFile(resolve(path)));
        }
    }

    static const SymbolPins& get()
    {
        static SymbolPins s_pins;
        return s_pins;
    }

    size_t count(const char* resID) const
    {
        auto it = _pins.find(resID);
        return it == _pins.end() ? 0 : it->second.size();
    }

    //pin i of symbol resID drawn at (x, y) with rotation rot and scale
    gui::Point pin(const char* resID, size_t i, double x, double y, float rot, float scale) const
    {
        auto it = _pins.find(resID);
        if (it == _pins.end() || i >= it->second.size())
            return gui::Point(x, y);
        const P& p = it->second[i];
        double c = std::cos(rot), s = std::sin(rot);
        double px = p.x * scale, py = p.y * scale;
        return gui::Point(x + px * c - py * s, y + px * s + py * c);
    }
};
