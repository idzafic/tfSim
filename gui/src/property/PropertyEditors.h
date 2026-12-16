//
//  TFSimGUI - property editors. Position (int) Kind is the editor of that kind; the exciter, PSS and governor
//  have one editor per type (gencontrol.py parameters differ per type): type 0 at (int) Kind, the other types
//  after Kind::Count (see editorPos).
//
#pragma once
#include <gui/PropertyEditorSwitcher.h>
#include <gui/PropertyEditor.h>
#include <gui/Properties.h>
#include <deque>
#include "GeneralProperty.h"

class PropertyEditors : public gui::PropertyEditorSwitcher
{
    struct Lists
    {
        gui::Properties general, generator, ibr, load, line, fault, seriesComp, arrester, ied, ct, vt, xfmr, dc, pi, sw;
        std::deque<gui::Properties> exc, pss, gov;
        Lists()
        {
            GeneralProperty::createProperties(general);
            prop::createProperties(g_generatorFields, countOf(g_generatorFields), generator);
            prop::createProperties(g_ibrFields, countOf(g_ibrFields), ibr);
            prop::createProperties(g_loadFields, countOf(g_loadFields), load);
            prop::createProperties(g_lineFields, countOf(g_lineFields), line);
            prop::createProperties(g_faultFields, countOf(g_faultFields), fault);
            prop::createProperties(g_seriesCompFields, countOf(g_seriesCompFields), seriesComp);
            prop::createProperties(g_arresterFields, countOf(g_arresterFields), arrester);
            prop::createProperties(g_iedFields, countOf(g_iedFields), ied);
            prop::createProperties(g_ctFields, countOf(g_ctFields), ct);
            prop::createProperties(g_vtFields, countOf(g_vtFields), vt);
            prop::createProperties(g_transformerFields, countOf(g_transformerFields), xfmr);
            prop::createProperties(g_dcFields, countOf(g_dcFields), dc);
            prop::createProperties(g_piFields, countOf(g_piFields), pi);
            for (const CtlType& t : g_exciterTypes) { exc.emplace_back(); prop::createProperties(t.fields, t.n, exc.back()); }
            for (const CtlType& t : g_pssTypes) { pss.emplace_back(); prop::createProperties(t.fields, t.n, pss.back()); }
            for (const CtlType& t : g_governorTypes) { gov.emplace_back(); prop::createProperties(t.fields, t.n, gov.back()); }
            SwitchProperty::createProperties(sw);
        }
    };

    static Lists& lists()
    {
        static Lists s_lists;
        return s_lists;
    }

    static constexpr size_t NEXC = sizeof(g_exciterTypes) / sizeof(CtlType);
    static constexpr size_t NPSS = sizeof(g_pssTypes) / sizeof(CtlType);
    static constexpr size_t NGOV = sizeof(g_governorTypes) / sizeof(CtlType);

protected:
    std::deque<gui::PropertyEditor> _editors;

    gui::PropertyEditor& make(const char* title, gui::Properties* props)
    {
        _editors.emplace_back(gui::tr(title), props);
        return _editors.back();
    }

public:
    PropertyEditors()
    : gui::PropertyEditorSwitcher((size_t) Kind::Count + (NEXC - 1) + (NPSS - 1) + (NGOV - 1))
    {
        Lists& l = lists();
        //order must follow enum Kind, then the extra controller types (editorPos)
        addView(&make("peGeneral", &l.general));
        addView(&make("peGenerator", &l.generator));
        addView(&make("peIBR", &l.ibr));
        addView(&make("peLoad", &l.load));
        addView(&make("peLine", &l.line));
        addView(&make("peFault", &l.fault));
        addView(&make("peSC", &l.seriesComp));
        addView(&make("peArrester", &l.arrester));
        addView(&make("peIED", &l.ied));
        addView(&make("peCT", &l.ct));
        addView(&make("peVT", &l.vt));
        addView(&make("peTransformer", &l.xfmr));
        addView(&make("peDC", &l.dc));
        addView(&make("peExciter", &l.exc[0]));
        addView(&make("pePSS", &l.pss[0]));
        addView(&make("peGovernor", &l.gov[0]));
        addView(&make("pePi", &l.pi));
        addView(&make("peSwitch", &l.sw));
        for (size_t i = 1; i < NEXC; ++i) addView(&make("peExciter", &l.exc[i]));
        for (size_t i = 1; i < NPSS; ++i) addView(&make("pePSS", &l.pss[i]));
        for (size_t i = 1; i < NGOV; ++i) addView(&make("peGovernor", &l.gov[i]));
    }

    //editor position of an element kind (typeIdx: controller type)
    static int editorPos(Kind k, int typeIdx = 0)
    {
        if (typeIdx <= 0)
            return (int) k;
        int base = (int) Kind::Count;
        if (k == Kind::Exciter) return base + typeIdx - 1;
        base += (int) NEXC - 1;
        if (k == Kind::PSS) return base + typeIdx - 1;
        base += (int) NPSS - 1;
        return base + typeIdx - 1;   //governor
    }

    static const Field* fieldsOf(Kind k, size_t& n)
    {
        switch (k)
        {
            case Kind::Generator: n = countOf(g_generatorFields); return g_generatorFields;
            case Kind::IBR: n = countOf(g_ibrFields); return g_ibrFields;
            case Kind::Load: n = countOf(g_loadFields); return g_loadFields;
            case Kind::Line: n = countOf(g_lineFields); return g_lineFields;
            case Kind::Fault: n = countOf(g_faultFields); return g_faultFields;
            case Kind::SeriesComp: n = countOf(g_seriesCompFields); return g_seriesCompFields;
            case Kind::Arrester: n = countOf(g_arresterFields); return g_arresterFields;
            case Kind::IED: n = countOf(g_iedFields); return g_iedFields;
            case Kind::CT: n = countOf(g_ctFields); return g_ctFields;
            case Kind::VT: n = countOf(g_vtFields); return g_vtFields;
            case Kind::Transformer: n = countOf(g_transformerFields); return g_transformerFields;
            case Kind::DCSource: n = countOf(g_dcFields); return g_dcFields;
            case Kind::Pi: n = countOf(g_piFields); return g_piFields;
            case Kind::General: n = countOf(g_generalFields); return g_generalFields;
            default: n = 0; return nullptr;
        }
    }
};
