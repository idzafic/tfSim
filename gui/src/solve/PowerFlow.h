//
//  TFSimGUI - power flow results written by tfsim (<tag>_powerflow.json): bus voltages and, per feeder,
//  the power into the bus; sources also carry the terminal voltage and angle.
//
#pragma once
#include <td/String.h>
#include <td/MutableString.h>
#include <vector>
#include <map>
#include <memory>
#include <fstream>
#include <iterator>
#include <cstdlib>
#include <cstring>
#include <cctype>

//minimal JSON reader (objects, arrays, strings, numbers, true/false/null)
struct JsonValue
{
    enum class Type {Null, Bool, Number, String, Array, Object} type = Type::Null;
    double num = 0;
    bool b = false;
    td::String str;
    std::vector<JsonValue> arr;
    std::map<td::String, JsonValue> obj;

    const JsonValue* get(const char* key) const
    {
        auto it = obj.find(td::String(key));
        return (it == obj.end()) ? nullptr : &it->second;
    }

    double number(const char* key, double def = 0) const
    {
        const JsonValue* v = get(key);
        return (v && v->type == Type::Number) ? v->num : def;
    }

    td::String string(const char* key) const
    {
        const JsonValue* v = get(key);
        return (v && v->type == Type::String) ? v->str : td::String();
    }
};

class JsonReader
{
    const char* _s;
    size_t _n;
    size_t _p = 0;

    void ws()
    {
        while (_p < _n && std::isspace((unsigned char) _s[_p]))
            ++_p;
    }

    bool at(const char* word) const
    {
        size_t m = strlen(word);
        return _p + m <= _n && memcmp(_s + _p, word, m) == 0;
    }

    bool parseString(td::String& str)
    {
        if (_s[_p] != '"')
            return false;
        ++_p;
        td::MutableString out;
        out.reserve(32);
        while (_p < _n && _s[_p] != '"')
        {
            char c = _s[_p++];
            if (c == '\\' && _p < _n)
            {
                char e = _s[_p++];
                switch (e)
                {
                    case 'n': out.append('\n'); break;
                    case 't': out.append('\t'); break;
                    case 'u': out.append('?'); _p += 4; break;
                    default: out.append(e); break;
                }
            }
            else
                out.append(c);
        }
        if (_p >= _n)
            return false;
        ++_p;
        str = out.getString().clone();
        return true;
    }

public:
    JsonReader(const td::String& s) : _s(s.c_str()), _n(s.length()) {}

    bool parse(JsonValue& v)
    {
        ws();
        if (_p >= _n)
            return false;
        char c = _s[_p];
        if (c == '{')
        {
            v.type = JsonValue::Type::Object;
            ++_p;
            ws();
            if (_s[_p] == '}') { ++_p; return true; }
            while (true)
            {
                ws();
                td::String key;
                if (!parseString(key))
                    return false;
                ws();
                if (_p >= _n || _s[_p] != ':')
                    return false;
                ++_p;
                if (!parse(v.obj[key]))
                    return false;
                ws();
                if (_p < _n && _s[_p] == ',') { ++_p; continue; }
                if (_p < _n && _s[_p] == '}') { ++_p; return true; }
                return false;
            }
        }
        if (c == '[')
        {
            v.type = JsonValue::Type::Array;
            ++_p;
            ws();
            if (_s[_p] == ']') { ++_p; return true; }
            while (true)
            {
                v.arr.emplace_back();
                if (!parse(v.arr.back()))
                    return false;
                ws();
                if (_p < _n && _s[_p] == ',') { ++_p; continue; }
                if (_p < _n && _s[_p] == ']') { ++_p; return true; }
                return false;
            }
        }
        if (c == '"')
        {
            v.type = JsonValue::Type::String;
            return parseString(v.str);
        }
        if (at("true")) { v.type = JsonValue::Type::Bool; v.b = true; _p += 4; return true; }
        if (at("false")) { v.type = JsonValue::Type::Bool; _p += 5; return true; }
        if (at("null")) { _p += 4; return true; }
        if (at("NaN")) { v.type = JsonValue::Type::Number; v.num = 0; _p += 3; return true; }
        char* end = nullptr;
        v.num = std::strtod(_s + _p, &end);
        if (end == _s + _p)
            return false;
        v.type = JsonValue::Type::Number;
        _p = (size_t) (end - _s);
        return true;
    }
};

struct PfFeeder
{
    td::String id;
    td::String side;
    td::String kind;
    double P_bus = 0, Q_bus = 0;     //MW, MVar into the bus
    bool hasTerminal = false;         //sources
    double V_term = 0, angle = 0;     //pu, deg
    double P_term = 0, Q_term = 0;    //MW, MVar
};

struct PowerFlow
{
    bool valid = false;
    bool stale = false;               //the network was edited after this result
    double V_left = 0, V_right = 0;   //bus voltages, pu
    std::vector<PfFeeder> feeders;

    const PfFeeder* find(const td::String& id) const
    {
        for (const auto& f : feeders)
            if (f.id == id)
                return &f;
        return nullptr;
    }

    bool load(const td::String& fileName)
    {
        *this = PowerFlow();
        std::ifstream f(fileName.c_str(), std::ios::binary);
        if (!f)
            return false;
        std::vector<char> buf((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
        if (buf.empty())
            return false;
        td::String txt(buf.data(), buf.size());
        JsonValue root;
        JsonReader rd(txt);
        if (!rd.parse(root) || root.type != JsonValue::Type::Object)
            return false;
        if (const JsonValue* vb = root.get("V_bus_pu"))
        {
            V_left = vb->number("left");
            V_right = vb->number("right");
        }
        if (const JsonValue* fs = root.get("feeders"))
        {
            for (const JsonValue& o : fs->arr)
            {
                PfFeeder p;
                p.id = o.string("id");
                p.side = o.string("side");
                p.kind = o.string("kind");
                p.P_bus = o.number("P_bus_MW");
                p.Q_bus = o.number("Q_bus_MVar");
                if (o.get("V_term_pu"))
                {
                    p.hasTerminal = true;
                    p.V_term = o.number("V_term_pu");
                    p.angle = o.number("V_term_angle_deg");
                    p.P_term = o.number("P_term_MW");
                    p.Q_term = o.number("Q_term_MVar");
                }
                feeders.push_back(p);
            }
        }
        valid = true;
        return true;
    }
};
