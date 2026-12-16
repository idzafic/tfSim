#include "XmlDoc.h"
#include <fstream>
#include <iterator>
#include <cstring>
#include <cstdlib>
#include <cstdio>
#include <cctype>

static const size_t NPOS = (size_t) -1;

static bool isNameChar(char c)
{
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_' || c == '-' || c == '.' || c == ':';
}

//position of ch in t[from, n), NPOS if none
static size_t findCh(const char* t, size_t n, size_t from, char ch)
{
    if (from >= n)
        return NPOS;
    const void* p = memchr(t + from, ch, n - from);
    return p ? (size_t) ((const char*) p - t) : NPOS;
}

//position of the pattern in t[from, n), NPOS if none
static size_t findStr(const char* t, size_t n, size_t from, const char* pat)
{
    size_t m = strlen(pat);
    if (m == 0 || n < m)
        return NPOS;
    for (size_t i = from; i + m <= n; ++i)
        if (t[i] == pat[0] && memcmp(t + i, pat, m) == 0)
            return i;
    return NPOS;
}

static bool startsAt(const char* t, size_t n, size_t pos, const char* pat)
{
    size_t m = strlen(pat);
    return pos + m <= n && memcmp(t + pos, pat, m) == 0;
}

//text of the name characters starting at p (p is moved past them)
static td::String readName(const char* t, size_t n, size_t& p)
{
    size_t b = p;
    while (p < n && isNameChar(t[p]))
        ++p;
    return td::String(t + b, p - b);
}

static void appendN(td::MutableString& m, const char* p, size_t len)
{
    if (len > 0)
        m.append(p, len);
}

td::String XmlDoc::escape(const td::String& s)
{
    const char* p = s.c_str();
    size_t n = s.length();
    td::MutableString r;
    r.reserve(n + 16);
    for (size_t i = 0; i < n; ++i)
    {
        switch (p[i])
        {
            case '&': r += "&amp;"; break;
            case '<': r += "&lt;"; break;
            case '>': r += "&gt;"; break;
            case '"': r += "&quot;"; break;
            default: r.append(p[i]);
        }
    }
    return r.getString().clone();
}

td::String XmlDoc::unescape(const char* s, size_t n)
{
    if (!memchr(s, '&', n))
        return td::String(s, n);
    td::MutableString r;
    r.reserve(n + 1);
    for (size_t i = 0; i < n; ++i)
    {
        if (s[i] == '&')
        {
            static const char* ent[][2] = {{"&amp;", "&"}, {"&lt;", "<"}, {"&gt;", ">"}, {"&quot;", "\""}, {"&apos;", "'"}};
            bool done = false;
            for (auto& e : ent)
            {
                if (startsAt(s, n, i, e[0]))
                {
                    r += e[1];
                    i += strlen(e[0]) - 1;
                    done = true;
                    break;
                }
            }
            if (!done)
                r.append(s[i]);
        }
        else
            r.append(s[i]);
    }
    return r.getString().clone();
}

bool XmlDoc::load(const td::String& fileName)
{
    std::ifstream f(fileName.c_str(), std::ios::binary);
    if (!f)
    {
        _error.format("Cannot open %s", fileName.c_str());
        return false;
    }
    std::vector<char> buf((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
    return setText(buf.empty() ? td::String() : td::String(buf.data(), buf.size()));
}

bool XmlDoc::save(const td::String& fileName) const
{
    std::ofstream f(fileName.c_str(), std::ios::binary);
    if (!f)
        return false;
    f.write(_text.c_str(), (std::streamsize) _text.length());
    return (bool) f;
}

bool XmlDoc::setText(const td::String& text)
{
    _text = text;
    return parse();
}

bool XmlDoc::splice(size_t pos, size_t len, const td::String& ins)
{
    const char* t = _text.c_str();
    size_t n = _text.length();
    td::MutableString m;
    m.reserve(n - len + ins.length() + 1);
    appendN(m, t, pos);
    appendN(m, ins.c_str(), ins.length());
    appendN(m, t + pos + len, n - pos - len);
    _text = m.getString().clone();
    return parse();
}

bool XmlDoc::parse()
{
    _elems.clear();
    _error = td::String();
    std::vector<int> stack;
    const char* t = _text.c_str();
    size_t n = _text.length();
    size_t i = 0;
    while (i < n)
    {
        size_t lt = findCh(t, n, i, '<');
        if (lt == NPOS)
            break;
        if (startsAt(t, n, lt, "<!--"))
        {
            size_t e = findStr(t, n, lt + 4, "-->");
            if (e == NPOS) { _error = "Unterminated comment"; return false; }
            i = e + 3;
            continue;
        }
        if (startsAt(t, n, lt, "<![CDATA["))
        {
            size_t e = findStr(t, n, lt, "]]>");
            if (e == NPOS) { _error = "Unterminated CDATA"; return false; }
            i = e + 3;
            continue;
        }
        if (lt + 1 < n && (t[lt + 1] == '?' || t[lt + 1] == '!'))
        {
            size_t e = findCh(t, n, lt, '>');
            if (e == NPOS) { _error = "Unterminated declaration"; return false; }
            i = e + 1;
            continue;
        }
        if (lt + 1 < n && t[lt + 1] == '/')
        {
            //end tag
            size_t e = findCh(t, n, lt, '>');
            if (e == NPOS || stack.empty()) { _error = "Unexpected end tag"; return false; }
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
        el.name = readName(t, n, p);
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
            a.name = readName(t, n, p);
            if (a.name.isEmpty()) { _error.format("Bad attribute in <%s>", el.name.c_str()); return false; }
            while (p < n && isspace((unsigned char) t[p])) ++p;
            if (p >= n || t[p] != '=') { _error.format("Missing = in <%s>", el.name.c_str()); return false; }
            ++p;
            while (p < n && isspace((unsigned char) t[p])) ++p;
            if (p >= n || (t[p] != '"' && t[p] != '\'')) { _error.format("Missing quote in <%s>", el.name.c_str()); return false; }
            a.quote = t[p];
            ++p;
            a.valPos = p;
            size_t q = findCh(t, n, p, a.quote);
            if (q == NPOS) { _error.format("Unterminated attribute in <%s>", el.name.c_str()); return false; }
            a.valLen = q - p;
            p = q + 1;
            el.attrs.push_back(a);
        }
        if (p >= n) { _error.format("Unterminated tag <%s>", el.name.c_str()); return false; }
        int idx = (int) _elems.size();
        bool selfClosing = el.selfClosing;
        _elems.push_back(std::move(el));
        if (!selfClosing)
            stack.push_back(idx);
        i = selfClosing ? p + 2 : p + 1;
    }
    if (!stack.empty())
    {
        _error.format("Unclosed element <%s>", _elems[(size_t) stack.back()].name.c_str());
        return false;
    }
    return true;
}

int XmlDoc::find(const char* name, int startAfter) const
{
    for (size_t i = (size_t) (startAfter + 1); i < _elems.size(); ++i)
        if (_elems[i].name.cCompare(name) == 0)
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
        if (e.parent == parent && e.name.cCompare(name) == 0)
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
    int cur = parent;
    const char* s = relPath;
    while (cur >= 0)
    {
        const char* e = strchr(s, '/');
        size_t len = e ? (size_t) (e - s) : strlen(s);
        td::String part(s, len);
        cur = child(cur, part.c_str());
        if (!e)
            break;
        s = e + 1;
    }
    return cur;
}

int XmlDoc::findWith(const char* name, const char* attrName, const char* value) const
{
    for (size_t i = 0; i < _elems.size(); ++i)
        if (_elems[i].name.cCompare(name) == 0 && attr((int) i, attrName).cCompare(value) == 0)
            return (int) i;
    return -1;
}

bool XmlDoc::hasAttr(int el, const char* name) const
{
    if (el < 0)
        return false;
    for (const Attr& a : _elems[(size_t) el].attrs)
        if (a.name.cCompare(name) == 0)
            return true;
    return false;
}

td::String XmlDoc::attr(int el, const char* name, const char* defVal) const
{
    if (el < 0)
        return td::String(defVal);
    for (const Attr& a : _elems[(size_t) el].attrs)
        if (a.name.cCompare(name) == 0)
            return unescape(_text.c_str() + a.valPos, a.valLen);
    return td::String(defVal);
}

double XmlDoc::attrD(int el, const char* name, double defVal) const
{
    td::String s = attr(el, name, "");
    if (s.isEmpty())
        return defVal;
    char* end = nullptr;
    double d = strtod(s.c_str(), &end);
    if (end == s.c_str())
        return defVal;
    return d;
}

bool XmlDoc::attrB(int el, const char* name, bool defVal) const
{
    td::String s = attr(el, name, "");
    if (s.isEmpty())
        return defVal;
    return s.compareConstStr("true") || s.compareConstStr("1") || s.compareConstStr("yes") || s.compareConstStr("True");
}

bool XmlDoc::setAttr(int el, const char* name, const td::String& value)
{
    if (el < 0 || el >= (int) _elems.size())
        return false;
    const Elem& e = _elems[(size_t) el];
    td::String esc = escape(value);
    for (const Attr& a : e.attrs)
    {
        if (a.name.cCompare(name) == 0)
            return splice(a.valPos, a.valLen, esc);
    }
    //insert before the tag end (keep a space before '/>')
    const char* t = _text.c_str();
    size_t pos = e.tagEnd;
    while (pos > e.tagBegin && isspace((unsigned char) t[pos - 1]))
        --pos;
    td::String ins;
    ins.format(" %s=\"%s\"", name, esc.c_str());
    return splice(pos, 0, ins);
}

bool XmlDoc::removeAttr(int el, const char* name)
{
    if (el < 0 || el >= (int) _elems.size())
        return false;
    const Elem& e = _elems[(size_t) el];
    const char* t = _text.c_str();
    for (const Attr& a : e.attrs)
    {
        if (a.name.cCompare(name) != 0)
            continue;
        //value end includes the closing quote; the name starts before ="
        size_t end = a.valPos + a.valLen + 1;
        size_t b = a.valPos;
        while (b > e.tagBegin && t[b - 1] != '=')
            --b;
        if (b > e.tagBegin)
            --b;   //at '='
        while (b > e.tagBegin && isspace((unsigned char) t[b - 1]))
            --b;
        b -= a.name.length();
        while (b > e.tagBegin && isspace((unsigned char) t[b - 1]))
            --b;
        return splice(b, end - b, td::String());
    }
    return false;
}

std::vector<td::String> XmlDoc::attrNames(int el) const
{
    std::vector<td::String> out;
    if (el < 0 || el >= (int) _elems.size())
        return out;
    for (const Attr& a : _elems[(size_t) el].attrs)
        out.push_back(a.name);
    return out;
}

bool XmlDoc::setAttrD(int el, const char* name, double value)
{
    td::String s;
    s.format("%.12g", value);
    return setAttr(el, name, s);
}

td::String XmlDoc::innerText(int el) const
{
    if (el < 0)
        return td::String();
    const Elem& e = _elems[(size_t) el];
    if (e.selfClosing)
        return td::String();
    return unescape(_text.c_str() + e.contentBegin, e.contentEnd - e.contentBegin);
}

bool XmlDoc::setInnerText(int el, const td::String& txt)
{
    if (el < 0 || el >= (int) _elems.size())
        return false;
    const Elem& e = _elems[(size_t) el];
    const char* p = txt.c_str();
    size_t n = txt.length();
    td::MutableString esc;
    esc.reserve(n + 16);
    for (size_t i = 0; i < n; ++i)
    {
        if (p[i] == '&') esc += "&amp;";
        else if (p[i] == '<') esc += "&lt;";
        else if (p[i] == '>') esc += "&gt;";
        else esc.append(p[i]);
    }
    if (e.selfClosing)
    {
        //<Trips/> -> <Trips>txt</Trips>
        size_t endTag = findCh(_text.c_str(), _text.length(), e.tagEnd, '>');
        td::MutableString ins;
        ins.reserve(esc.length() + e.name.length() + 8);
        ins += ">";
        appendN(ins, esc.c_str(), esc.length());
        ins += "</";
        ins += e.name;
        ins += ">";
        return splice(e.tagEnd, endTag - e.tagEnd + 1, ins.getString().clone());
    }
    return splice(e.contentBegin, e.contentEnd - e.contentBegin, esc.getString().clone());
}

int XmlDoc::addChild(int parent, const char* name)
{
    if (parent < 0 || parent >= (int) _elems.size())
        return -1;
    const Elem& e = _elems[(size_t) parent];
    const char* t = _text.c_str();
    size_t n = _text.length();
    //indentation of the parent line
    size_t ls = e.tagBegin;
    while (ls > 0 && t[ls - 1] != '\n')
        --ls;
    size_t indEnd = ls;
    while (indEnd < e.tagBegin && (t[indEnd] == ' ' || t[indEnd] == '\t'))
        ++indEnd;
    td::String pInd(t + ls, indEnd - ls);
    td::String cInd;
    cInd.format("%s  ", pInd.c_str());
    bool ok = false;
    if (e.selfClosing)
    {
        size_t s = e.tagEnd;
        while (s > e.tagBegin && isspace((unsigned char) t[s - 1]))
            --s;
        td::String ins;
        ins.format(">\n%s<%s />\n%s</%s>", cInd.c_str(), name, pInd.c_str(), e.name.c_str());
        ok = splice(s, e.tagEnd + 2 - s, ins);
    }
    else
    {
        size_t ce = e.contentEnd;
        size_t tailLen = pInd.length() + 1;   //"\n" + parent indentation before the end tag
        bool tail = ce >= tailLen && t[ce - tailLen] == '\n' && memcmp(t + ce - pInd.length(), pInd.c_str(), pInd.length()) == 0;
        td::String ins;
        if (tail)
        {
            ins.format("%s<%s />\n", cInd.c_str(), name);
            ok = splice(ce - pInd.length(), 0, ins);
        }
        else
        {
            ins.format("\n%s<%s />\n%s", cInd.c_str(), name, pInd.c_str());
            ok = splice(ce, 0, ins);
        }
    }
    (void) n;
    if (!ok)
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
