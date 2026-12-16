//
//  TFSimGUI - text preserving XML document.
//
//  The tfsim network file is full of explanatory comments. The GUI edits attribute values and the text of a few
//  elements in place, so the file keeps its comments, order and formatting. After every edit the document is
//  parsed again (the files are a few kB). Element indices stay valid because edits never add or remove elements.
//
#pragma once
#include <td/String.h>
#include <td/MutableString.h>
#include <vector>

class XmlDoc
{
public:
    struct Attr
    {
        td::String name;
        size_t valPos = 0;   //position of the first character of the value (after the quote)
        size_t valLen = 0;
        char quote = '"';
    };

    struct Elem
    {
        td::String name;
        int parent = -1;
        int depth = 0;
        size_t tagBegin = 0;     //position of '<'
        size_t tagEnd = 0;       //position of '>' (or of '/' in '/>')
        bool selfClosing = false;
        size_t contentBegin = 0; //after '>' of the start tag
        size_t contentEnd = 0;   //position of '<' of the end tag
        std::vector<Attr> attrs;
    };

protected:
    td::String _text;
    std::vector<Elem> _elems;
    td::String _error;

    bool parse();
    static td::String unescape(const char* p, size_t len);
    //replaces len characters at pos with ins (insLen characters) and parses the document again
    bool splice(size_t pos, size_t len, const td::String& ins);

public:
    static td::String escape(const td::String& s);

    bool load(const td::String& fileName);
    bool save(const td::String& fileName) const;
    bool setText(const td::String& text);
    const td::String& getText() const { return _text; }
    const td::String& getError() const { return _error; }

    size_t size() const { return _elems.size(); }
    const Elem& elem(int i) const { return _elems[(size_t) i]; }

    //first element with this name (anywhere), -1 if none
    int find(const char* name, int startAfter = -1) const;
    //direct child of parent with this name, -1 if none
    int child(int parent, const char* name, int nth = 0) const;
    //child by relative path "Transformer/Neutral", "" returns parent
    int path(int parent, const char* relPath) const;
    //first element with this name whose attribute attrName equals value
    int findWith(const char* name, const char* attrName, const char* value) const;

    bool hasAttr(int el, const char* attr) const;
    td::String attr(int el, const char* attr, const char* defVal = "") const;
    double attrD(int el, const char* attr, double defVal = 0) const;
    bool attrB(int el, const char* attr, bool defVal = false) const;

    //replaces or inserts the attribute; returns false if the element does not exist
    bool setAttr(int el, const char* attr, const td::String& value);
    bool setAttrD(int el, const char* attr, double value);
    //removes the attribute (and the white space before it); false if it does not exist
    bool removeAttr(int el, const char* attr);
    //names of all attributes of the element, in document order
    std::vector<td::String> attrNames(int el) const;

    //appends an empty child element <name /> and returns its index (indices after it shift by one)
    int addChild(int parent, const char* name);

    td::String innerText(int el) const;
    bool setInnerText(int el, const td::String& txt);
};
