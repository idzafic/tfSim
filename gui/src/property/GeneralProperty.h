//
//  TFSimGUI - general settings shown when nothing is selected: solver, fault, acquisition, scenario text
//  and the Python interpreter that runs tfsim.
//
#pragma once
#include "ElementProperty.h"
#include "../AppSettings.h"

class GeneralProperty : public ElementProperty
{
public:
    enum class Key : td::UINT4 {Trips = 1000, Python, TFSimSrc, OutDir};
protected:
    std::function<void(const std::string&)> _onError;
public:
    static size_t nFields() { return countOf(g_generalFields); }

    static void createProperties(gui::Properties& props)
    {
        using namespace gui;
        prop::createProperties(g_generalFields, countOf(g_generalFields), props);
        props.push_back().setGroup(tr("grpScenario"));
        {
            auto& p = props.push_back();
            p.set((td::UINT4) Key::Trips, tr("tripsAll"), td::Variant(td::String("")), tr("tripsAllTT"));
        }
        props.push_back().setGroup(tr("grpPython"));
        {
            auto& p = props.push_back();
            p.set((td::UINT4) Key::Python, tr("pyExe"), td::Variant(td::String("")), tr("pyExeTT"));
        }
        {
            auto& p = props.push_back();
            p.set((td::UINT4) Key::TFSimSrc, tr("pySrc"), td::Variant(td::String("")), tr("pySrcTT"));
        }
        {
            auto& p = props.push_back();
            p.set((td::UINT4) Key::OutDir, tr("outDir"), td::Variant(td::String("")), tr("outDirTT"));
            p.setReadOnly();
        }
    }

    void bindRoot(NetworkModel* model)
    {
        Element e;
        e.kind = Kind::General;
        e.id = "GENERAL";
        bind(model, e, g_generalFields, countOf(g_generalFields));
    }

    void onError(const std::function<void(const std::string&)>& fn) { _onError = fn; }

    void getValues(gui::PropertyValues& pv) const override
    {
        if (!_model)
            return;
        ElementProperty::getValues(pv);
        pv.setValueByKey((td::UINT4) Key::Trips, td::Variant(td::String(_model->tripsText())));
        pv.setValueByKey((td::UINT4) Key::Python, td::Variant(td::String(AppSettings::get().python)));
        pv.setValueByKey((td::UINT4) Key::TFSimSrc, td::Variant(td::String(AppSettings::get().tfsimSrc)));
        pv.setValueByKey((td::UINT4) Key::OutDir, td::Variant(td::String(AppSettings::outDir(*_model))));
    }

    void applyExtra(td::UINT4 key, const td::Variant& v)
    {
        std::string s = prop::toS(v);
        switch ((Key) key)
        {
            case Key::Trips:
            {
                if (s == _model->tripsText())
                    return;
                std::string err;
                if (!_model->setTripsText(s, &err))
                {
                    if (_onError) _onError(err);
                    return;
                }
                if (_onChanged) _onChanged();
                break;
            }
            case Key::Python:
                if (s != AppSettings::get().python)
                {
                    AppSettings::get().python = s;
                    AppSettings::get().save();
                }
                break;
            case Key::TFSimSrc:
                if (s != AppSettings::get().tfsimSrc)
                {
                    AppSettings::get().tfsimSrc = s;
                    AppSettings::get().save();
                }
                break;
            default:
                break;
        }
    }

    void setValues(gui::PropertyValues& pv) override
    {
        ElementProperty::setValues(pv);
        for (td::UINT4 k = (td::UINT4) Key::Trips; k <= (td::UINT4) Key::TFSimSrc; ++k)
        {
            const td::Variant& v = pv.getValueByKey(k);
            if (v.getType() != td::TD_NONE)
                applyExtra(k, v);
        }
    }

    void setValue(td::UINT4 key, gui::PropertyValues& pv) override
    {
        if (key >= (td::UINT4) Key::Trips)
            applyExtra(key, pv.getLastChangedValue());
        else
            ElementProperty::setValue(key, pv);
    }
};
