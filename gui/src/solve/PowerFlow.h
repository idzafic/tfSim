//
//  TFSimGUI - power flow results written by tfsim (<tag>_powerflow.json): bus voltages and, per feeder,
//  the power into the bus; sources also carry the terminal voltage and angle.
//
#pragma once
#include <string>
#include <vector>
#include <map>
#include <memory>
#include <fstream>
#include <sstream>
#include <cstdlib>
#include <cctype>

//minimal JSON reader (objects, arrays, strings, numbers, true/false/null)
struct JsonValue
{
    enum class Type {Null, Bool, Number, String, Array, Object} type = Type::Null;
    double num = 0;
    bool b = false;
    std::string str;
    std::vector<JsonValue> arr;
    std::map<std::string, JsonValue> obj;

    const JsonValue* get(const std::string& key) const
    {
        auto it = obj.find(key);
        return (it == obj.end()) ? nullptr : &it->second;
    }

    double number(const std::string& key, double def = 0) const
    {
        const JsonValue* v = get(key);
        return (v && v->type == Type::Number) ? v->num : def;
    }

    std::string string(const std::string& key) const
    {
        const JsonValue* v = get(key);
        return (v && v->type == Type::String) ? v->str : std::string();
    }
};

class JsonReader
{
    const std::string& _s;
    size_t _p = 0;

    void ws()
    {
        while (_p < _s.size() && std::isspace((unsigned char) _s[_p]))
            ++_p;
    }

    bool parseString(std::string& out)
    {
        if (_s[_p] != '"')
            return false;
        ++_p;
        while (_p < _s.size() && _s[_p] != '"')
        {
            char c = _s[_p++];
            if (c == '\\' && _p < _s.size())
            {
                char e = _s[_p++];
                switch (e)
                {
                    case 'n': out += '\n'; break;
                    case 't': out += '\t'; break;
                    case 'u': out += '?'; _p += 4; break;
                    default: out += e; break;
                }
            }
            else
                out += c;
        }
        if (_p >= _s.size())
            return false;
        ++_p;
        return true;
    }

public:
    JsonReader(const std::string& s) : _s(s) {}

    bool parse(JsonValue& v)
    {
        ws();
        if (_p >= _s.size())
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
                std::string key;
                if (!parseString(key))
                    return false;
                ws();
                if (_p >= _s.size() || _s[_p] != ':')
                    return false;
                ++_p;
                if (!parse(v.obj[key]))
                    return false;
                ws();
                if (_p < _s.size() && _s[_p] == ',') { ++_p; continue; }
                if (_p < _s.size() && _s[_p] == '}') { ++_p; return true; }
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
                if (_p < _s.size() && _s[_p] == ',') { ++_p; continue; }
                if (_p < _s.size() && _s[_p] == ']') { ++_p; return true; }
                return false;
            }
        }
        if (c == '"')
        {
            v.type = JsonValue::Type::String;
            return parseString(v.str);
        }
        if (_s.compare(_p, 4, "true") == 0) { v.type = JsonValue::Type::Bool; v.b = true; _p += 4; return true; }
        if (_s.compare(_p, 5, "false") == 0) { v.type = JsonValue::Type::Bool; _p += 5; return true; }
        if (_s.compare(_p, 4, "null") == 0) { _p += 4; return true; }
        if (_s.compare(_p, 3, "NaN") == 0) { v.type = JsonValue::Type::Number; v.num = 0; _p += 3; return true; }
        char* end = nullptr;
        v.num = std::strtod(_s.c_str() + _p, &end);
        if (end == _s.c_str() + _p)
            return false;
        v.type = JsonValue::Type::Number;
        _p = end - _s.c_str();
        return true;
    }
};

struct PfFeeder
{
    std::string id;
    std::string side;
    std::string kind;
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

    const PfFeeder* find(const std::string& id) const
    {
        for (const auto& f : feeders)
            if (f.id == id)
                return &f;
        return nullptr;
    }

    bool load(const std::string& fileName)
    {
        *this = PowerFlow();
        std::ifstream f(fileName);
        if (!f)
            return false;
        std::stringstream ss;
        ss << f.rdbuf();
        std::string txt = ss.str();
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
