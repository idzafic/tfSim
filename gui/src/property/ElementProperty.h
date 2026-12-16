//
//  TFSimGUI - property adaptors between the XML model and the natGUI property editor.
//
#pragma once
#include <gui/IProperty.h>
#include <gui/Properties.h>
#include <gui/PropertyValues.h>
#include <td/String.h>
#include <deque>
#include <vector>
#include <td/MutableString.h>
#include <cstring>
#include <functional>
#include <cstdlib>
#include <cstdio>
#include <cmath>
#include <algorithm>
#include "../model/Fields.h"
#include "../model/NetworkModel.h"

namespace prop
{
    //vector group "YNd5" <-> hv "YN", lv "d", clock 5
    inline void splitVec(const td::String& g, td::String& hv, td::String& lv, int& clock)
    {
        const char* p = g.c_str();
        size_t i = 0;
        while (p[i] && isupper((unsigned char) p[i]))
            ++i;
        size_t j = i;
        while (p[j] && islower((unsigned char) p[j]))
            ++j;
        hv = (i > 0) ? td::String(p, i) : td::String("YN");
        lv = (j > i) ? td::String(p + i, j - i) : td::String("yn");
        clock = p[j] ? atoi(p + j) : 0;
    }

    //string lists for combos must outlive the editors
    inline std::vector<td::String>& comboStrings(const char* items)
    {
        static std::deque<std::pair<td::String, std::vector<td::String>>> s_lists;
        for (auto& l : s_lists)
            if (l.first.cCompare(items) == 0)
                return l.second;
        s_lists.push_back({td::String(items), {}});
        auto& v = s_lists.back().second;
        const char* b = items;
        while (true)
        {
            const char* e = strchr(b, '|');
            v.push_back(td::String(b, e ? (size_t) (e - b) : strlen(b)));
            if (!e)
                break;
            b = e + 1;
        }
        return v;
    }

    inline int comboIndex(const char* items, const td::String& val)
    {
        auto& l = comboStrings(items);
        for (size_t i = 0; i < l.size(); ++i)
            if (val == l[i])
                return (int) i;
        //case insensitive second try
        for (size_t i = 0; i < l.size(); ++i)
            if (val.cCompareNoCase(l[i].c_str()) == 0)
                return (int) i;
        return 0;
    }

    inline double toD(const td::Variant& v)
    {
        switch (v.getType())
        {
            case td::real8: return v.r8Val();
            case td::real4: return (double) v.r4Val();
            case td::int4: return (double) v.i4Val();
            case td::uint4: return (double) v.u4Val();
            case td::boolean: return v.boolVal() ? 1.0 : 0.0;
            default: return atof(v.toString().c_str());
        }
    }

    inline td::String toS(const td::Variant& v)
    {
        return v.toString();
    }

    inline td::String num(double d)
    {
        td::String s;
        s.format("%.10g", d);
        return s;
    }

    inline td::String label(const char* id)
    {
        td::String s = gui::tr(id);
        return s;
    }

    //fills the property list for the editor of one element kind
    inline void createProperties(const Field* fields, size_t n, gui::Properties& props, td::UINT4 keyBase = 1)
    {
        props.reserve(n + 8);
        for (size_t i = 0; i < n; ++i)
        {
            const Field& f = fields[i];
            auto& p = props.push_back();
            td::UINT4 key = keyBase + (td::UINT4) i;
            td::String lbl = label(f.label);
            switch (f.kind)
            {
                case FK::Group:
                    p.setGroup(lbl);
                    break;
                case FK::Real:
                {
                    td::Variant v(f.def);
                    p.set(key, lbl, v, td::String(f.attr));
                    if (f.dec >= 0)
                        p.setDecimalPointsAndThSep(f.dec, false);
                    break;
                }
                case FK::Int:
                case FK::VecClock:
                {
                    td::Variant v((td::INT4) f.def);
                    p.set(key, lbl, v, td::String(f.attr));
                    break;
                }
                case FK::Bool:
                {
                    td::Variant v(f.def != 0);
                    p.set(key, lbl, v);   //the control tool tip is the text of the check box: none, the label is in front
                    break;
                }
                case FK::Combo:
                case FK::BoolCombo:
                case FK::VecHV:
                case FK::VecLV:
                {
                    td::Variant v(td::int4);
                    p.set(key, lbl, v, td::String(f.attr));
                    p.setPresentation(gui::Property::Presentation::Combo);
                    auto& l = comboStrings(f.combo);
                    p.setStringList(l.data(), l.size());
                    break;
                }
                case FK::Str:
                case FK::ReadOnly:
                {
                    td::Variant v(td::String(""));
                    p.set(key, lbl, v, td::String(f.attr));
                    if (f.kind == FK::ReadOnly)
                        p.setReadOnly();
                    break;
                }
            }
        }
    }
} //namespace prop

//Binds one element (or the root for the general settings) to a field table
class ElementProperty : public gui::IProperty
{
protected:
    NetworkModel* _model = nullptr;
    Element _elem;
    const Field* _fields = nullptr;
    size_t _nFields = 0;
    std::function<void()> _onChanged;
    bool _typeChanged = false;   //a controller type changed: the editor has to be switched

    bool isController() const
    {
        return _elem.kind == Kind::Exciter || _elem.kind == Kind::PSS || _elem.kind == Kind::Governor;
    }

    int xml() const
    {
        return _model ? _model->xmlOf(_elem) : -1;
    }

    td::Variant readField(const Field& f) const
    {
        const XmlDoc& d = _model->doc();
        int el = d.path(xml(), f.sub);
        switch (f.kind)
        {
            case FK::Real: return td::Variant(d.attrD(el, f.attr, f.def));
            case FK::Int: return td::Variant((td::INT4) d.attrD(el, f.attr, f.def));
            case FK::Bool:
                if (el < 0 && isController())
                    return td::Variant(false);   //no <Exciter> etc.: not in use
                return td::Variant(d.attrB(el, f.attr, f.def != 0));
            case FK::BoolCombo: return td::Variant((td::INT4) (d.attrB(el, f.attr, f.def != 0) ? 1 : 0));
            case FK::VecHV:
            case FK::VecLV:
            case FK::VecClock:
            {
                td::String hv, lv;
                int clk = 0;
                prop::splitVec(d.attr(el, "connection", "YNyn0"), hv, lv, clk);
                if (f.kind == FK::VecClock)
                    return td::Variant((td::INT4) clk);
                return td::Variant((td::INT4) prop::comboIndex(f.combo, f.kind == FK::VecHV ? hv : lv));
            }
            case FK::Combo:
            {
                td::String s = d.attr(el, f.attr, "");
                td::INT4 idx = s.isEmpty() ? 0 : (td::INT4) prop::comboIndex(f.combo, s);
                return td::Variant(idx);
            }
            default:
                return td::Variant(d.attr(el, f.attr, ""));
        }
    }

    //returns true if the value differs from the current one and was written
    bool writeField(const Field& f, const td::Variant& v)
    {
        if (f.kind == FK::Group || f.kind == FK::ReadOnly)
            return false;
        td::String newVal;
        switch (f.kind)
        {
            case FK::Real:
            {
                double d = prop::toD(v);
                if (prop::toD(readField(f)) == d)
                    return false;
                newVal = prop::num(d);
                break;
            }
            case FK::Int:
            {
                long k = lround(prop::toD(v));
                if (lround(prop::toD(readField(f))) == k)
                    return false;
                newVal.format("%ld", k);
                break;
            }
            case FK::Bool:
            {
                bool b = (v.getType() == td::boolean) ? v.boolVal() : (prop::toD(v) != 0);
                bool cur = readField(f).boolVal();
                if (cur == b)
                    return false;
                newVal = b ? "true" : "false";
                break;
            }
            case FK::VecHV:
            case FK::VecLV:
            case FK::VecClock:
            {
                long cur = lround(prop::toD(readField(f)));
                long nv = lround(prop::toD(v));
                if (cur == nv)
                    return false;
                const XmlDoc& d = _model->doc();
                td::String hv, lv;
                int clk = 0;
                prop::splitVec(d.attr(xml(), "connection", "YNyn0"), hv, lv, clk);
                if (f.kind == FK::VecClock)
                {
                    if (nv < 0 || nv > 11)
                        return false;
                    clk = (int) nv;
                }
                else
                {
                    auto& l = prop::comboStrings(f.combo);
                    if (nv < 0 || nv >= (long) l.size())
                        return false;
                    (f.kind == FK::VecHV ? hv : lv) = l[(size_t) nv];
                }
                newVal.format("%s%s%d", hv.c_str(), lv.c_str(), clk);
                break;
            }
            case FK::BoolCombo:
            {
                bool b = lround(prop::toD(v)) != 0;
                if ((readField(f).i4Val() != 0) == b)
                    return false;
                newVal = b ? "true" : "false";
                break;
            }
            case FK::Combo:
            {
                int idx = (int) lround(prop::toD(v));
                auto& l = prop::comboStrings(f.combo);
                if (idx < 0 || idx >= (int) l.size())
                    return false;
                const XmlDoc& d = _model->doc();
                int el = d.path(xml(), f.sub);
                td::String cur = d.attr(el, f.attr, "");
                newVal = l[(size_t) idx];
                if (cur == newVal || (cur.isEmpty() && idx == 0))
                    return false; //unchanged, or the default that a missing attribute already means
                break;
            }
            case FK::Str:
            {
                newVal = prop::toS(v);
                if (newVal == prop::toS(readField(f)))
                    return false;
                break;
            }
            default:
                return false;
        }
        //CT, VT, IED and the parts of a source chain may not exist in the XML yet
        int el = _model->ensurePath(_model->ensureXmlOf(_elem), f.sub);
        if (el < 0)
            return false;
        XmlDoc& doc = _model->doc();
        //a new <Machine> without a model is the sixth order model in tfsim: keep the classical machine shown here
        if (f.sub && strcmp(f.sub, "Machine") == 0 && !doc.hasAttr(el, "model"))
            doc.setAttr(el, "model", "classical");
        doc.setAttr(el, f.attr, newVal);
        if (isController() && f.attr && strcmp(f.attr, "type") == 0)
            _typeChanged = true;
        _model->setModified(true);
        return true;
    }

    //after a controller type change: drop the parameters the new type does not have (tfsim rejects them)
    void removeForeignParams()
    {
        _typeChanged = false;
        XmlDoc& d = _model->doc();
        int el = xml();
        td::String type = d.attr(el, "type", "");
        size_t n = 0;
        const Field* fl = ctlFields(_elem.kind, type, n);
        if (!fl)
            return;
        for (const td::String& a : d.attrNames(el))
        {
            if (a.compareConstStr("use") || a.compareConstStr("type"))
                continue;
            bool known = false;
            for (size_t i = 0; i < n && !known; ++i)
                known = (a.cCompare(fl[i].attr) == 0);
            if (!known)
                d.removeAttr(el, a.c_str());
        }
    }

public:
    //field table of a controller type (nullptr for an unknown type)
    static const Field* ctlFields(Kind k, const td::String& type, size_t& n, int* pIdx = nullptr)
    {
        const CtlType* t = nullptr;
        size_t cnt = 0;
        if (k == Kind::Exciter) { t = g_exciterTypes; cnt = countOf2(g_exciterTypes); }
        else if (k == Kind::PSS) { t = g_pssTypes; cnt = countOf2(g_pssTypes); }
        else if (k == Kind::Governor) { t = g_governorTypes; cnt = countOf2(g_governorTypes); }
        for (size_t i = 0; i < cnt; ++i)
        {
            const char* a = t[i].type;
            bool same = type.cCompareNoCase(a) == 0;
            bool alias = strcmp(a, "IEEET1") == 0 && type.cCompareNoCase("DC1A") == 0;
            if (same || alias || (i == 0 && type.isEmpty()))
            {
                n = t[i].n;
                if (pIdx)
                    *pIdx = (int) i;
                return t[i].fields;
            }
        }
        n = 0;
        return nullptr;
    }

    template <typename T, size_t N>
    static constexpr size_t countOf2(const T (&)[N]) { return N; }

    ElementProperty() {}

    void bind(NetworkModel* model, const Element& elem, const Field* fields, size_t n)
    {
        _model = model;
        _elem = elem;
        _fields = fields;
        _nFields = n;
    }

    void onChanged(const std::function<void()>& fn)
    {
        _onChanged = fn;
    }

    const Element& getElement() const
    {
        return _elem;
    }

    void getValues(gui::PropertyValues& propValues) const override
    {
        if (!_model)
            return;
        for (size_t i = 0; i < _nFields; ++i)
        {
            const Field& f = _fields[i];
            if (f.kind == FK::Group)
                continue;
            propValues.setValueByKey((td::UINT4) (i + 1), readField(f));
        }
    }

    void setValues(gui::PropertyValues& propValues) override
    {
        if (!_model)
            return;
        bool changed = false;
        for (size_t i = 0; i < _nFields; ++i)
        {
            const Field& f = _fields[i];
            if (f.kind == FK::Group || f.kind == FK::ReadOnly)
                continue;
            const td::Variant& v = propValues.getValueByKey((td::UINT4) (i + 1));
            if (v.getType() == td::TD_NONE)
                continue;
            changed |= writeField(f, v);
        }
        if (_typeChanged)
            removeForeignParams();
        if (changed && _onChanged)
            _onChanged();
    }

    void setValue(td::UINT4 key, gui::PropertyValues& propValues) override
    {
        if (!_model || key == 0 || key > _nFields)
            return;
        const td::Variant& v = propValues.getLastChangedValue();
        if (writeField(_fields[key - 1], v) && _onChanged)
            _onChanged();
    }
};

//Switch: initial state and the exact toggle times (a switch can toggle several times)
class SwitchProperty : public gui::IProperty
{
public:
    enum class Key : td::UINT4 {Id = 1, Owner, Initial, Times, Count, FinalState};
protected:
    NetworkModel* _model = nullptr;
    Element _elem;
    std::function<void()> _onChanged;
    std::function<void(const td::String&)> _onError;
public:
    static void createProperties(gui::Properties& props)
    {
        using namespace gui;
        props.reserve(8);
        props.push_back().setGroup(tr("grpSwitch"));
        {
            auto& p = props.push_back();
            p.set((td::UINT4) Key::Id, tr("swId"), td::Variant(td::String("")));
            p.setReadOnly();
        }
        {
            auto& p = props.push_back();
            p.set((td::UINT4) Key::Owner, tr("swOwner"), td::Variant(td::String("")));
            p.setReadOnly();
        }
        props.push_back().setGroup(tr("grpScenario"));
        {
            auto& p = props.push_back();
            p.set((td::UINT4) Key::Initial, tr("swInitial"), td::Variant(td::int4), tr("swInitialTT"));
            p.setPresentation(gui::Property::Presentation::Combo);
            auto& l = prop::comboStrings("closed|open");
            p.setStringList(l.data(), l.size());
        }
        {
            auto& p = props.push_back();
            p.set((td::UINT4) Key::Times, tr("swTimes"), td::Variant(td::String("")), tr("swTimesTT"));
        }
        {
            auto& p = props.push_back();
            p.set((td::UINT4) Key::Count, tr("swCount"), td::Variant((td::INT4) 0));
            p.setReadOnly();
        }
        {
            auto& p = props.push_back();
            p.set((td::UINT4) Key::FinalState, tr("swFinal"), td::Variant(td::String("")));
            p.setReadOnly();
        }
    }

    void bind(NetworkModel* model, const Element& elem)
    {
        _model = model;
        _elem = elem;
    }

    void onChanged(const std::function<void()>& fn) { _onChanged = fn; }
    void onError(const std::function<void(const td::String&)>& fn) { _onError = fn; }

    void getValues(gui::PropertyValues& pv) const override
    {
        if (!_model)
            return;
        pv.setValueByKey((td::UINT4) Key::Id, td::Variant(_elem.id));
        td::String owner = _elem.owner.compareConstStr("FAULT") ? td::String(_elem.slot == 0 ? "Fault resistor" : "Fault arc") : _elem.owner;
        pv.setValueByKey((td::UINT4) Key::Owner, td::Variant(owner));
        pv.setValueByKey((td::UINT4) Key::Initial, td::Variant((td::INT4) (_model->initialClosed(_elem.id) ? 0 : 1)));
        pv.setValueByKey((td::UINT4) Key::Times, td::Variant(_model->togglesOf(_elem.id)));
        td::INT4 n = 0;
        for (const Toggle& t : _model->toggles())
            if (t.sw == _elem.id)
                ++n;
        pv.setValueByKey((td::UINT4) Key::Count, td::Variant(n));
        bool fin = _model->closedAt(_elem.id, 1e300);
        pv.setValueByKey((td::UINT4) Key::FinalState, td::Variant(td::String(fin ? "closed" : "open")));
    }

    void apply(td::UINT4 key, const td::Variant& v)
    {
        if (key == (td::UINT4) Key::Initial)
        {
            bool closed = lround(prop::toD(v)) == 0;
            if (closed != _model->initialClosed(_elem.id))
            {
                _model->setInitialClosed(_elem.id, closed);
                if (_onChanged) _onChanged();
            }
        }
        else if (key == (td::UINT4) Key::Times)
        {
            td::String s = prop::toS(v);
            if (s == _model->togglesOf(_elem.id))
                return;
            td::String err;
            if (!_model->setTogglesOf(_elem.id, s, &err))
            {
                if (_onError) _onError(err);
                return;
            }
            if (_onChanged) _onChanged();
        }
    }

    void setValues(gui::PropertyValues& pv) override
    {
        apply((td::UINT4) Key::Initial, pv.getValueByKey((td::UINT4) Key::Initial));
        apply((td::UINT4) Key::Times, pv.getValueByKey((td::UINT4) Key::Times));
    }

    void setValue(td::UINT4 key, gui::PropertyValues& pv) override
    {
        apply(key, pv.getLastChangedValue());
    }
};
