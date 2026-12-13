#include "XmlDoc.h"
#include <fstream>
#include <sstream>
#include <cstring>
#include <cstdlib>
#include <cstdio>
#include <cctype>

static bool isNameChar(char c)
{
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_' || c == '-' || c == '.' || c == ':';
}

std::string XmlDoc::escape(const std::string& s)
{
    std::string r;
    r.reserve(s.size());
    for (char c : s)
    {
        switch (c)
        {
            case '&': r += "&amp;"; break;
            case '<': r += "&lt;"; break;
            case '>': r += "&gt;"; break;
            case '"': r += "&quot;"; break;
            default: r += c;
        }
    }
    return r;
}

std::string XmlDoc::unescape(const std::string& s)
{
    if (s.find('&') == std::string::npos)
        return s;
    std::string r;
    for (size_t i = 0; i < s.size(); ++i)
    {
        if (s[i] == '&')
        {
            static const char* ent[][2] = {{"&amp;", "&"}, {"&lt;", "<"}, {"&gt;", ">"}, {"&quot;", "\""}, {"&apos;", "'"}};
            bool done = false;
            for (auto& e : ent)
            {
                size_t n = strlen(e[0]);
                if (s.compare(i, n, e[0]) == 0)
                {
                    r += e[1];
                    i += n - 1;
                    done = true;
                    break;
                }
            }
            if (!done)
                r += s[i];
        }
        else
            r += s[i];
    }
    return r;
}

bool XmlDoc::load(const std::string& fileName)
{
    std::ifstream f(fileName, std::ios::binary);
    if (!f)
    {
        _error = "Cannot open " + fileName;
        return false;
    }
    std::stringstream ss;
    ss << f.rdbuf();
    return setText(ss.str());
}

bool XmlDoc::save(const std::string& fileName) const
{
    std::ofstream f(fileName, std::ios::binary);
    if (!f)
        return false;
    f << _text;
    return (bool) f;
}

bool XmlDoc::setText(const std::string& text)
{
    _text = text;
    return parse();
}

bool XmlDoc::parse()
{
    _elems.clear();
    _error.clear();
    std::vector<int> stack;
    const std::string& t = _text;
    size_t n = t.size();
    size_t i = 0;
    while (i < n)
    {
        size_t lt = t.find('<', i);
        if (lt == std::string::npos)
            break;
        if (t.compare(lt, 4, "<!--") == 0)
        {
            size_t e = t.find("-->", lt + 4);
            if (e == std::string::npos) { _error = "Unterminated comment"; return false; }
            i = e + 3;
            continue;
        }
        if (t.compare(lt, 9, "<![CDATA[") == 0)
        {
            size_t e = t.find("]]>", lt);
            if (e == std::string::npos) { _error = "Unterminated CDATA"; return false; }
            i = e + 3;
            continue;
        }
        if (lt + 1 < n && (t[lt + 1] == '?' || t[lt + 1] == '!'))
        {
            size_t e = t.find('>', lt);
            if (e == std::string::npos) { _error = "Unterminated declaration"; return false; }
            i = e + 1;
            continue;
        }
        if (lt + 1 < n && t[lt + 1] == '/')
        {
            //end tag
            size_t e = t.find('>', lt);
            if (e == std::string::npos || stack.empty()) { _error = "Unexpected end tag"; return false; }
            _elems[(size_t) stack.back()].contentEnd = lt;
            stack.pop_back();
            i = e + 1;
            continue;
        }
        //start tag
        Elem el;
        el.tagBegin = lt;
        el.parent = stack.empty() ? -1 : stack.back();
        el.depth = (int) stack.size();
        size_t p = lt + 1;
        while (p < n && isNameChar(t[p]))
            el.name += t[p++];
        //attributes
        while (p < n)
        {
            while (p < n && isspace((unsigned char) t[p]))
                ++p;
            if (p >= n) break;
            if (t[p] == '>')
            {
                el.tagEnd = p;
                el.contentBegin = p + 1;
                break;
            }
            if (t[p] == '/' && p + 1 < n && t[p + 1] == '>')
            {
                el.tagEnd = p;
                el.selfClosing = true;
                el.contentBegin = el.contentEnd = p;
                break;
            }
            Attr a;
            while (p < n && isNameChar(t[p]))
                a.name += t[p++];
            if (a.name.empty()) { _error = "Bad attribute in <" + el.name + ">"; return false; }
            while (p < n && isspace((unsigned char) t[p])) ++p;
            if (p >= n || t[p] != '=') { _error = "Missing = in <" + el.name + ">"; return false; }
            ++p;
            while (p < n && isspace((unsigned char) t[p])) ++p;
            if (p >= n || (t[p] != '"' && t[p] != '\'')) { _error = "Missing quote in <" + el.name + ">"; return false; }
            a.quote = t[p];
            ++p;
            a.valPos = p;
            size_t q = t.find(a.quote, p);
            if (q == std::string::npos) { _error = "Unterminated attribute in <" + el.name + ">"; return false; }
            a.valLen = q - p;
            p = q + 1;
            el.attrs.push_back(a);
        }
        if (p >= n) { _error = "Unterminated tag <" + el.name + ">"; return false; }
        int idx = (int) _elems.size();
        bool selfClosing = el.selfClosing;
        _elems.push_back(std::move(el));
        if (!selfClosing)
            stack.push_back(idx);
        i = selfClosing ? p + 2 : p + 1;
    }
    if (!stack.empty())
    {
        _error = "Unclosed element <" + _elems[(size_t) stack.back()].name + ">";
        return false;
    }
    return true;
}

int XmlDoc::find(const char* name, int startAfter) const
{
    for (size_t i = (size_t) (startAfter + 1); i < _elems.size(); ++i)
        if (_elems[i].name == name)
            return (int) i;
    return -1;
}

int XmlDoc::child(int parent, const char* name, int nth) const
{
    if (parent < 0)
        return -1;
    for (size_t i = (size_t) parent + 1; i < _elems.size(); ++i)
    {
        const Elem& e = _elems[i];
        if (e.depth <= _elems[(size_t) parent].depth)
            break;
        if (e.parent == parent && e.name == name)
        {
            if (nth == 0)
                return (int) i;
            --nth;
        }
    }
    return -1;
}

int XmlDoc::path(int parent, const char* relPath) const
{
    if (!relPath || !*relPath)
        return parent;
    std::string p(relPath);
    int cur = parent;
    size_t s = 0;
    while (cur >= 0 && s <= p.size())
    {
        size_t e = p.find('/', s);
        std::string part = p.substr(s, e == std::string::npos ? std::string::npos : e - s);
        cur = child(cur, part.c_str());
        if (e == std::string::npos)
            break;
        s = e + 1;
    }
    return cur;
}

int XmlDoc::findWith(const char* name, const char* attrName, const char* value) const
{
    for (size_t i = 0; i < _elems.size(); ++i)
        if (_elems[i].name == name && attr((int) i, attrName) == value)
            return (int) i;
    return -1;
}

bool XmlDoc::hasAttr(int el, const char* name) const
{
    if (el < 0)
        return false;
    for (const Attr& a : _elems[(size_t) el].attrs)
        if (a.name == name)
            return true;
    return false;
}

std::string XmlDoc::attr(int el, const char* name, const char* defVal) const
{
    if (el < 0)
        return defVal;
    for (const Attr& a : _elems[(size_t) el].attrs)
        if (a.name == name)
            return unescape(_text.substr(a.valPos, a.valLen));
    return defVal;
}

double XmlDoc::attrD(int el, const char* name, double defVal) const
{
    std::string s = attr(el, name, "");
    if (s.empty())
        return defVal;
    char* end = nullptr;
    double d = strtod(s.c_str(), &end);
    if (end == s.c_str())
        return defVal;
    return d;
}

bool XmlDoc::attrB(int el, const char* name, bool defVal) const
{
    std::string s = attr(el, name, "");
    if (s.empty())
        return defVal;
    return s == "true" || s == "1" || s == "yes" || s == "True";
}

bool XmlDoc::setAttr(int el, const char* name, const std::string& value)
{
    if (el < 0 || el >= (int) _elems.size())
        return false;
    const Elem& e = _elems[(size_t) el];
    std::string esc = escape(value);
    for (const Attr& a : e.attrs)
    {
        if (a.name == name)
        {
            _text.replace(a.valPos, a.valLen, esc);
            return parse();
        }
    }
    //insert before the tag end (keep a space before '/>')
    size_t pos = e.tagEnd;
    while (pos > e.tagBegin && isspace((unsigned char) _text[pos - 1]))
        --pos;
    std::string ins = " ";
    ins += name;
    ins += "=\"" + esc + "\"";
    _text.insert(pos, ins);
    return parse();
}

bool XmlDoc::removeAttr(int el, const char* name)
{
    if (el < 0 || el >= (int) _elems.size())
        return false;
    const Elem& e = _elems[(size_t) el];
    for (const Attr& a : e.attrs)
    {
        if (a.name != name)
            continue;
        //value end includes the closing quote; the name starts before ="
        size_t end = a.valPos + a.valLen + 1;
        size_t b = a.valPos;
        while (b > e.tagBegin && _text[b - 1] != '=')
            --b;
        if (b > e.tagBegin)
            --b;   //at '='
        while (b > e.tagBegin && isspace((unsigned char) _text[b - 1]))
            --b;
        b -= a.name.size();
        while (b > e.tagBegin && isspace((unsigned char) _text[b - 1]))
            --b;
        _text.erase(b, end - b);
        return parse();
    }
    return false;
}

std::vector<std::string> XmlDoc::attrNames(int el) const
{
    std::vector<std::string> out;
    if (el < 0 || el >= (int) _elems.size())
        return out;
    for (const Attr& a : _elems[(size_t) el].attrs)
        out.push_back(a.name);
    return out;
}

bool XmlDoc::setAttrD(int el, const char* name, double value)
{
    char buf[64];
    snprintf(buf, sizeof(buf), "%.12g", value);
    return setAttr(el, name, buf);
}

std::string XmlDoc::innerText(int el) const
{
    if (el < 0)
        return "";
    const Elem& e = _elems[(size_t) el];
    if (e.selfClosing)
        return "";
    return unescape(_text.substr(e.contentBegin, e.contentEnd - e.contentBegin));
}

bool XmlDoc::setInnerText(int el, const std::string& txt)
{
    if (el < 0 || el >= (int) _elems.size())
        return false;
    const Elem& e = _elems[(size_t) el];
    std::string esc;
    for (char c : txt)
    {
        if (c == '&') esc += "&amp;";
        else if (c == '<') esc += "&lt;";
        else if (c == '>') esc += "&gt;";
        else esc += c;
    }
    if (e.selfClosing)
    {
        //<Trips/> -> <Trips>txt</Trips>
        size_t endTag = _text.find('>', e.tagEnd);
        _text.replace(e.tagEnd, endTag - e.tagEnd + 1, ">" + esc + "</" + e.name + ">");
    }
    else
        _text.replace(e.contentBegin, e.contentEnd - e.contentBegin, esc);
    return parse();
}

int XmlDoc::addChild(int parent, const char* name)
{
    if (parent < 0 || parent >= (int) _elems.size())
        return -1;
    const Elem& e = _elems[(size_t) parent];
    size_t ls = _text.rfind('\n', e.tagBegin);
    ls = (ls == std::string::npos) ? 0 : ls + 1;
    std::string pInd;
    for (size_t i = ls; i < e.tagBegin && (_text[i] == ' ' || _text[i] == '\t'); ++i)
        pInd += _text[i];
    std::string cInd = pInd + "  ";
    std::string tag = "<" + std::string(name) + " />";
    if (e.selfClosing)
    {
        size_t s = e.tagEnd;
        while (s > e.tagBegin && isspace((unsigned char) _text[s - 1]))
            --s;
        _text.replace(s, e.tagEnd + 2 - s, ">\n" + cInd + tag + "\n" + pInd + "</" + e.name + ">");
    }
    else
    {
        size_t ce = e.contentEnd;
        std::string tail = "\n" + pInd;
        if (ce >= tail.size() && _text.compare(ce - tail.size(), tail.size(), tail) == 0)
            _text.insert(ce - pInd.size(), cInd + tag + "\n" + pInd.substr(0, 0));
        else
            _text.insert(ce, "\n" + cInd + tag + "\n" + pInd);
    }
    if (!parse())
        return -1;
    int found = -1;
    for (int k = 0; ; ++k)
    {
        int c = child(parent, name, k);
        if (c < 0)
            break;
        found = c;
    }
    return found;
}
