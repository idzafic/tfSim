//
//  TFSimGUI - network canvas. Draws the two terminal network with XML symbols.
//  Symbols can be selected (not moved or deleted). Double click on a switch flips its initial state.
//
#pragma once
#include <gui/ViewportCanvas.h>
#include <gui/Symbol.h>
#include <gui/Shape.h>
#include <gui/DrawableString.h>
#include <gui/InputDevice.h>
#include <gui/Application.h>
#include <functional>
#include <cmath>
#include <td/String.h>
#include <td/MutableString.h>
#include <vector>
#include "../model/NetworkModel.h"
#include "SymbolPins.h"

class NetworkCanvas : public gui::ViewportCanvas
{
    struct Hit
    {
        td::String id;
        gui::Rect r;
    };

    //layout in model coordinates
    static constexpr double XBL = 380;   //left bus
    static constexpr double XBR = 1000;  //right bus
    static constexpr double YLINE = 330; //line
    static constexpr double YBUS0 = 130;
    static constexpr double YBUS1 = 560;
    static constexpr float SC = 1.6f;    //symbol scale
    static constexpr double ROWY[3] = {180, 330, 480};
    //source chain, distances from the bus: switch at 45, pi equivalent, transformer, source
    static constexpr double XPI = 95;
    static constexpr double XTR = 175;
    static constexpr double XSRC = 245;
    static constexpr double PIW = 30;    //pi box
    static constexpr double PIH = 22;

protected:
    NetworkModel* _model = nullptr;
    td::String _selected;
    std::vector<Hit> _hits;
    gui::Symbol _gen, _asGen, _xfmr, _wyeGnd, _wye, _delta, _brkClosed, _brkOpen, _load, _resistor;
    gui::Symbol _battery, _dcGen, _pv;
    gui::Symbol _ibr, _arrester, _seriesCap, _fault, _arc, _ied, _ct, _vt, _cvt, _vtM, _cvtM;
    //Symbol::draw reads the attribs as an array with one entry per group (attached symbols use the same array),
    //so each colour is an array that covers the symbol with the most groups
    static constexpr int NGROUPS = 8;
    gui::SymbolDrawingAttribs _grey[NGROUPS];   //de-energized: 50 % gray
    gui::SymbolDrawingAttribs _on[NGROUPS];     //energized: system text colour
    gui::SymbolDrawingAttribs _faultSw[NGROUPS];  //fault switches S7 and S8 (colour set at drawing time)
    double _tView = 0;                 //time (ms) whose switch states are drawn
    std::function<void(const Element*)> _onSelect;
    std::function<void()> _onModelChanged;

protected:
    //id of a part of a source chain: "G1" + ".PI"
    static td::String partId(const td::String& id, const char* suffix)
    {
        td::String s;
        s.format("%s%s", id.c_str(), suffix);
        return s;
    }

    static bool isRight(const td::String& side) { return side.compareConstStr("right"); }
    static bool isFault(const td::String& owner) { return owner.compareConstStr("FAULT"); }

    double xAt(double km) const
    {
        double len = _model->lineLength();
        if (len <= 0)
            len = 1;
        double f = km / len;
        if (f < 0) f = 0;
        if (f > 1) f = 1;
        return XBL + f * (XBR - XBL);
    }

    void text(const td::String& s, double x, double y, td::ColorID clr = td::ColorID::SysText, gui::Font::ID fnt = gui::Font::ID::SystemSmaller)
    {
        gui::DrawableString::draw(s, gui::Point(x, y), fnt, clr);
    }
    
    //text in a rectangle, centred horizontally, at its top
    void text(const td::String& s, const gui::Rect& r, td::ColorID clr = td::ColorID::SysText, gui::Font::ID fnt = gui::Font::ID::SystemSmaller)
    {
        gui::DrawableString::draw(s, r, fnt, clr, td::TextAlignment::Center, td::VAlignment::Top);
    }

    void textCentered(const td::String& s, double x, double y, td::ColorID clr = td::ColorID::SysText, gui::Font::ID fnt = gui::Font::ID::SystemSmaller)
    {
        gui::Rect r(x - 80, y, x + 80, y + 18);
        gui::DrawableString::draw(s, r, fnt, clr, td::TextAlignment::Center);
    }

    void line(double x1, double y1, double x2, double y2, td::ColorID clr, float w = 1.5f, td::LinePattern p = td::LinePattern::Solid)
    {
        gui::Shape::drawLine(gui::Point(x1, y1), gui::Point(x2, y2), clr, w, p);
    }

    //connection point i of symbol resID drawn at (x, y) with rotation rot and the canvas symbol scale
    static gui::Point pin(const char* resID, size_t i, double x, double y, float rot = 0)
    {
        return SymbolPins::get().pin(resID, i, x, y, rot, SC);
    }

    void wire(const gui::Point& a, const gui::Point& b, td::ColorID clr, float w = 1.5f)
    {
        gui::Shape::drawLine(a, b, clr, w);
    }

    void addHit(const td::String& id, double l, double t, double r, double b)
    {
        _hits.push_back({id, gui::Rect(l, t, r, b)});
    }

    //vector group "YNd5" -> hv and lv winding symbols
    gui::Symbol* windingSymbol(const td::String& w)
    {
        if (w.compareConstStr("YN") || w.compareConstStr("yn"))
            return &_wyeGnd;
        if (w.compareConstStr("Y") || w.compareConstStr("y"))
            return &_wye;
        return &_delta;
    }

    void windings(int xmlEl, td::String& hv, td::String& lv) const
    {
        const XmlDoc& d = _model->doc();
        int tr = d.child(xmlEl, "Transformer");
        td::String g = d.attr(tr, "connection", "YNyn0");
        //leading capitals are the hv winding, the lower case letters after them the lv winding
        const char* p = g.c_str();
        size_t i = 0;
        while (p[i] && isupper((unsigned char) p[i]))
            ++i;
        size_t j = i;
        while (p[j] && islower((unsigned char) p[j]))
            ++j;
        hv = td::String(p, i);
        lv = td::String(p + i, j - i);
        //grounding by <Neutral side=.. type=isolated>
        for (int k = 0; ; ++k)
        {
            int n = d.child(tr, "Neutral", k);
            if (n < 0)
                break;
            td::String side = d.attr(n, "side", "hv");
            td::String type = d.attr(n, "type", "");
            bool lvSide = side.compareConstStr("lv");
            td::String& w = lvSide ? lv : hv;
            if (type.compareConstStr("isolated"))
                w = lvSide ? "y" : "Y";
        }
    }

public:
    static td::ColorID faultColor()
    {
        return gui::Application::isDarkMode() ? td::ColorID::LightCoral : td::ColorID::DarkRed;
    }

protected:
    const gui::SymbolDrawingAttribs* attribsFor(bool inService) const
    {
        return inService ? _on : _grey;
    }

    void drawSwitch(const Element& sw, double x, double y, float rot)
    {
        bool inS = _model->isInService(sw);
        bool closed = _model->switchClosed(sw.id, _tView);
        bool en = _model->isEnergized(sw, _tView);   //the switch belongs to its group: gray when open
        gui::Symbol& s = closed ? _brkClosed : _brkOpen;
        //the fault switches are red: light red on a dark background, dark red on a light one
        bool faultSw = isFault(sw.owner) && inS;
        td::ColorID red = faultColor();
        if (faultSw)
            for (int i = 0; i < NGROUPS; ++i)
                _faultSw[i].lineColor = red;
        s.draw(x, y, rot, faultSw ? _faultSw : attribsFor(en), SC);
        size_t n = 0;
        for (const Toggle& t : _model->toggles())
            if (t.sw == sw.id)
                ++n;
        td::String lbl = sw.id;
        if (n > 0)
            lbl.format("%s (%dx)", sw.id.c_str(), (int) n);
        td::ColorID clr = n > 0 && inS ? td::ColorID::DarkOrange : (en ? td::ColorID::SysText : td::ColorID::Gray);
        if (faultSw)
            clr = red;
        if (std::fabs(rot) < 0.1f)
            textCentered(lbl, x, y - 34, clr);
        else
            text(lbl, x + 14, y - 8, clr);
        addHit(sw.id, x - 18, y - 18, x + 18, y + 18);
    }

    void drawChain(const Element& e)
    {
        bool left = !isRight(e.side);
        double dir = left ? -1 : 1;   //away from the bus
        double xb = left ? XBL : XBR;
        double y = ROWY[e.slot % 3];
        bool inS = _model->isInService(e);
        bool busEn = _model->networkEnergized(_tView);
        bool en = _model->isEnergized(e, _tView);   //in service, switch closed at _tView, network energized
        td::ColorID wire_ = en ? td::ColorID::SysText : td::ColorID::Gray;
        td::ColorID busWire = busEn ? td::ColorID::SysText : td::ColorID::Gray;
        const XmlDoc& d = _model->doc();
        int xe = _model->xmlOf(e);

        double xSw = xb + dir * 45;
        double xPi = xb + dir * XPI;
        double xTr = xb + dir * XTR;
        double xSrc = xb + dir * XSRC;   //connection point of the source symbol

        //wires end on the connection points of the symbols: bus -> switch -> transformer (hv) -> (lv) source
        float rot = left ? (float) M_PI : 0.0f;
        size_t swBus = left ? 1 : 0;   //switch pins: 0 at -x, 1 at +x (drawn without rotation)
        int hvGroup = left ? 1 : 0;    //transformer pins = its groups: 0 primary (-x), 1 secondary (+x)
        int lvGroup = left ? 0 : 1;
        wire(gui::Point(xb, y), pin(":brkClosed", swBus, xSw, y), wire_);
        //switch -> pi equivalent -> transformer (an unused pi is bypassed: dotted box, wire through it)
        gui::Point piIn(xPi - dir * PIW / 2, y), piOut(xPi + dir * PIW / 2, y);
        wire(pin(":brkClosed", 1 - swBus, xSw, y), piIn, wire_);
        wire(piOut, pin(":xfmr", (size_t) hvGroup, xTr, y), wire_);
        const char* srcID = e.kind == Kind::Generator ? ":gen" : (e.kind == Kind::IBR ? ":ibr" : ":load");
        wire(pin(":xfmr", (size_t) lvGroup, xTr, y), pin(srcID, 0, xSrc, y, rot), wire_);
        //bus dot
        gui::Shape::drawRect(gui::Rect(xb - 3, y - 3, xb + 3, y + 3), busWire);

        //switch, and the transformer label XFMRn with the index of the chain in Figure 1
        int idx = NetworkModel::figureIndex(e);
        td::String xfmrLbl;
        xfmrLbl.format("XFMR%d", idx);
        for (const Element& s : _model->elements())
            if (s.kind == Kind::Switch && s.owner == e.id)
                drawSwitch(s, xSw, y, 0);
        textCentered(xfmrLbl, xTr, y - 34, en ? td::ColorID::SysText : td::ColorID::Gray);
        drawPi(e, xPi, y, piIn, piOut, idx, en, wire_);

        //transformer with winding connections (hv towards the bus)
        td::String hv, lv;
        windings(xe, hv, lv);
        _xfmr.attachSymbol(hvGroup, 0, *windingSymbol(hv), 1);
        _xfmr.attachSymbol(lvGroup, 0, *windingSymbol(lv), 1);
        _xfmr.draw(xTr, y, 0, attribsFor(en), SC);
        _xfmr.removeAttachedSymbol(0, 0);
        _xfmr.removeAttachedSymbol(1, 0);
        int tr = d.child(xe, "Transformer");
        td::String buf;
        buf.format("%g/%g kV %s", d.attrD(tr, "kV_hv", 0), d.attrD(tr, "kV_lv", 0), d.attr(tr, "connection").c_str());
        textCentered(buf, xTr, y + 26, en ? td::ColorID::SysText : td::ColorID::Gray);

        //source
        td::String lbl = e.id;
        switch (e.kind)
        {
            case Kind::Generator:
                _gen.attachSymbol(0, 0, _asGen, 1);
                _gen.draw(xSrc, y, rot, attribsFor(en), SC);
                _gen.removeAttachedSymbol(0, 0);
                drawControllers(e, xSrc, y, dir, en);
                lbl.format("%s  %g MVA %s", e.id.c_str(), d.attrD(xe, "S_MVA", 0), d.attr(xe, "bus_type").c_str());
                break;
            case Kind::IBR:
            {
                _ibr.draw(xSrc, y, rot, attribsFor(en), SC);
                //DC source behind the converter (energy flows from DC to AC)
                int dc = d.child(xe, "DC");
                td::String src = d.attr(dc, "source", "battery");
                bool dcGen = src.compareConstStr("dc_generator"), pv = src.compareConstStr("pv");
                double xDc = pin(":ibr", 1, xSrc, y, rot).x;   //DC source on the DC pin of the converter
                gui::Symbol& ds = dcGen ? _dcGen : (pv ? _pv : _battery);
                ds.draw(xDc, y, rot, attribsFor(en), SC);
                td::String dcl;
                if (dcGen)
                    dcl = "DC gen, \u221E";
                else if (pv)
                    dcl.format("PV %g V", d.attrD(dc, "V_nom_V", 0));
                else
                {
                    double cap = d.attrD(dc, "capacity_MWh", 0);
                    td::String chem = d.attr(dc, "chemistry", "Li-ion");
                    if (cap > 0)
                        dcl.format("%s %g MWh", chem.c_str(), cap);
                    else
                        dcl.format("%s, \u221E", chem.c_str());
                }
                textCentered(dcl, xDc + dir * 20 * SC, y - 40, en ? td::ColorID::SysText : td::ColorID::Gray, gui::Font::ID::SystemSmallest);
            }
                lbl.format("%s  %g MW %s", e.id.c_str(), d.attrD(xe, "P_MW", 0), d.attr(xe, "mode").c_str());
                break;
            case Kind::Load:
                _load.draw(xSrc, y, rot, attribsFor(en), SC);
                lbl.format("%s  %g+j%g MVA", e.id.c_str(), d.attrD(xe, "P_MW", 0), d.attrD(xe, "Q_MVar", 0));
                break;
            default:
                break;
        }
        if (!inS)
            lbl += " (off)";
        double xLbl = xSrc + dir * 36;
        textCentered(lbl, xLbl, y + 26, en ? td::ColorID::SysText : td::ColorID::Gray, inS ? gui::Font::ID::SystemSmallerBold : gui::Font::ID::SystemSmaller);
        //power flow result (terminal voltage and angle of sources, power into the bus)
        const PowerFlow& pf = _model->powerFlow();
        if (inS && pf.valid)
        {
            if (const PfFeeder* f = pf.find(e.id))
            {
                td::ColorID c = pf.stale ? td::ColorID::Gray : td::ColorID::DodgerBlue;
                if (f->hasTerminal)
                {
                    buf.format("%.4f pu \u2220 %.2f\u00B0", f->V_term, f->angle);
                    textCentered(buf, xLbl, y + 42, c, gui::Font::ID::SystemSmaller);
                }
                buf.format("P %.1f MW  Q %.1f MVar", f->P_bus, f->Q_bus);
                textCentered(buf, xLbl, y + (f->hasTerminal ? 57 : 42), c, gui::Font::ID::SystemSmaller);
            }
        }
        addChainHits(e);
    }

    //pi equivalent PIn of a source chain (n: index of its switch and transformer): solid box with the symbol
    //when in use, dotted box with the wire through it when bypassed
    void drawPi(const Element& e, double xPi, double y, const gui::Point& a, const gui::Point& b,
                int idx, bool en, td::ColorID wireClr)
    {
        const Element* pi = _model->findElement(partId(e.id, ".PI"));
        bool use = pi && _model->isInService(*pi);
        td::ColorID clr = (use && en) ? td::ColorID::SysText : td::ColorID::Gray;
        gui::Rect r(xPi - PIW / 2, y - PIH / 2, xPi + PIW / 2, y + PIH / 2);
        if (use)
        {
            gui::Shape::drawRect(r, clr, 1.5f);
            gui::DrawableString::draw("\u03C0", gui::Rect(r.left, r.top + 1, r.right, r.bottom), gui::Font::ID::SystemSmaller, clr, td::TextAlignment::Center);
        }
        else
        {
            gui::Point p[5] = {{r.left, r.top}, {r.right, r.top}, {r.right, r.bottom}, {r.left, r.bottom}, {r.left, r.top}};
            for (int k = 0; k < 4; ++k)
                gui::Shape::drawLine(p[k], p[k + 1], td::ColorID::Gray, 1.0f, td::LinePattern::Dot);
            gui::Shape::drawLine(a, b, wireClr, 1.5f);
        }
        td::String lbl;
        lbl.format("\u03C0%d", idx);
        textCentered(lbl, xPi, y - 34, clr);
    }

    //AVR, PSS and GOV blocks: solid when in use, dotted when not; signal lines to the machine
    void drawControllers(const Element& e, double xSrc, double y, double dir, bool en)
    {
        const char* sfx[3] = {".AVR", ".PSS", ".GOV"};
        const char* lbl[3] = {"AVR", "PSS", "GOV"};
        const XmlDoc& d = _model->doc();
        for (int i = 0; i < 3; ++i)
        {
            const Element* c = _model->findElement(partId(e.id, sfx[i]));
            bool use = c && _model->isInService(*c);
            td::ColorID clr = (use && en) ? td::ColorID::SysText : td::ColorID::Gray;
            gui::Rect b = ctlBox(i, xSrc, y, dir);
            if (use)
                gui::Shape::drawRect(b, clr, 1.0f);
            else
            {
                gui::Point pts[5] = {{b.left, b.top}, {b.right, b.top}, {b.right, b.bottom}, {b.left, b.bottom}, {b.left, b.top}};
                for (int k = 0; k < 4; ++k)
                    gui::Shape::drawLine(pts[k], pts[k + 1], clr, 1.0f, td::LinePattern::Dot);
            }
            td::String t = lbl[i];
            if (use && c)
            {
                td::String ty = d.attr(_model->xmlOf(*c), "type", "");
                if (!ty.isEmpty())
                    t = ty;
            }
            gui::Rect tr(b.left - 6, b.top + 1, b.right + 6, b.bottom);
            gui::DrawableString::draw(t, tr, gui::Font::ID::SystemSmallest, clr, td::TextAlignment::Center);
            //signal line to the machine
            double xm = xSrc + dir * 20 * SC;
            gui::Shape::drawLine(gui::Point((b.left + b.right) / 2, b.bottom), gui::Point(xm, y - 12 * SC), clr, 1.0f, td::LinePattern::Dot);
        }
    }

    //controller blocks of a generator above its symbol: AVR, PSS, GOV
    static gui::Rect ctlBox(int i, double xSrc, double y, double dir)
    {
        double xc = xSrc + dir * 32 + (i - 1) * 38;
        return gui::Rect(xc - 17, y - 60, xc + 17, y - 42);
    }

    //hit rectangles of a source chain; the parts are added after the source, so a click on a part selects it
    void addChainHits(const Element& e)
    {
        bool left = !isRight(e.side);
        double dir = left ? -1 : 1;
        double xb = left ? XBL : XBR;
        double y = ROWY[e.slot % 3];
        double xSw = xb + dir * 45, xPi = xb + dir * XPI, xTr = xb + dir * XTR, xSrc = xb + dir * XSRC;
        auto span = [&](double a, double b, double t, double bt, const td::String& id)
        {
            addHit(id, std::min(a, b), t, std::max(a, b), bt);
        };
        double ext = (e.kind == Kind::IBR) ? 40 * SC : 80;
        span(xSrc, xSrc + dir * ext, y - 30, y + 30, e.id);
        span(xTr - 32, xTr + 32, y - 24, y + 42, partId(e.id, ".T"));
        span(xPi - PIW / 2 - 4, xPi + PIW / 2 + 4, y - PIH / 2 - 22, y + PIH / 2 + 4, partId(e.id, ".PI"));
        if (e.kind == Kind::IBR)
            span(xSrc + dir * 40 * SC, xSrc + dir * 120, y - 40, y + 24, partId(e.id, ".DC"));
        if (e.kind == Kind::Generator)
        {
            const char* sfx[3] = {".AVR", ".PSS", ".GOV"};
            for (int i = 0; i < 3; ++i)
            {
                gui::Rect b = ctlBox(i, xSrc, y, dir);
                addHit(partId(e.id, sfx[i]), b.left, b.top, b.right, b.bottom);
            }
        }
        for (const Element& s : _model->elements())
            if (s.kind == Kind::Switch && s.owner == e.id)
                addHit(s.id, xSw - 18, y - 18, xSw + 18, y + 18);
    }

    //measurement chain of one terminal; x offsets from the bus towards the line
    static constexpr double XCT = 30;    //current transformer in the line
    static constexpr double XVT = 110;   //voltage transformer tap (its secondary reaches back to below the IED)
    static constexpr double XIED = 54;   //IED box
    static constexpr double YIED = YLINE - 92;

    void drawMeasurement(bool right, bool netEn, bool drawIt)
    {
        const char* sd = right ? "right" : "left";
        double dir = right ? -1 : 1;          //towards the line
        double xb = right ? XBR : XBL;
        double xCT = xb + dir * XCT, xVT = xb + dir * XVT, xIED = xb + dir * XIED;
        td::String ctID, vtID, iedID;
        ctID.format("CT_%s", sd);
        vtID.format("VT_%s", sd);
        iedID.format("IED_%s", sd);
        const Element* ct = _model->findElement(ctID);
        const Element* vt = _model->findElement(vtID);
        const XmlDoc& d = _model->doc();
        bool ctJA = ct && d.attrB(_model->xmlOf(*ct), "use", false);
        //a capacitor divider unless the VT is the inductive model; the secondary faces the IED (mirrored on the left)
        bool cvt = !vt || !d.attr(_model->xmlOf(*vt), "model", "cvt").compareConstStr("inductive");
        double ctTop = YLINE - 8 * SC;
        gui::Symbol& vs = cvt ? (right ? _cvt : _cvtM) : (right ? _vt : _vtM);
        const char* vsID = cvt ? (right ? ":cvt" : ":cvtM") : (right ? ":vt" : ":vtM");
        double vtBottom = YLINE + 36 * SC;
        gui::Point sec = pin(vsID, 1, xVT, YLINE, 0);   //secondary terminal, not grounded
        if (drawIt)
        {
            td::ColorID txt = netEn ? td::ColorID::SysText : td::ColorID::Gray;
            //bus to CT
            wire(gui::Point(xb, YLINE), pin(":ct", right ? 1 : 0, xCT, YLINE), txt, 2.5f);
            _ct.draw(xCT, YLINE, 0, attribsFor(netEn), SC);
            //VT on the tap; the primary returns to its ground, the secondary goes to the IED
            vs.draw(xVT, YLINE, 0, attribsFor(netEn), SC);
            gui::Shape::drawRect(gui::Rect(xVT - 2.5, YLINE - 2.5, xVT + 2.5, YLINE + 2.5), txt);
            //secondary signals to the IED (dotted)
            gui::Rect box(xIED - 12 * SC, YIED - 8 * SC, xIED + 12 * SC, YIED + 8 * SC);
            double yIn = box.bottom;
            line(xCT, ctTop, xCT, yIn + 10, td::ColorID::DodgerBlue, 1, td::LinePattern::Dot);
            line(xCT, yIn + 10, xIED - 6 * dir, yIn + 10, td::ColorID::DodgerBlue, 1, td::LinePattern::Dot);
            line(xIED - 6 * dir, yIn + 10, xIED - 6 * dir, yIn, td::ColorID::DodgerBlue, 1, td::LinePattern::Dot);
            line(sec.x, sec.y, sec.x, yIn, td::ColorID::DodgerBlue, 1, td::LinePattern::Dot);
            _ied.draw(xIED, YIED, 0, _on, SC);
            //labels
            textCentered(right ? "IED 2" : "IED 1", xIED, box.top - 18, td::ColorID::SysText, gui::Font::ID::SystemSmallerBold);
            text(ctJA ? "CT (JA)" : "CT", xCT - (right ? -4 : 22), YLINE + 9, txt, gui::Font::ID::SystemSmallest);
            textCentered(cvt ? "CVT" : "VT", xVT, vtBottom + 4, txt, gui::Font::ID::SystemSmallest);
        }
        gui::Rect box(xIED - 12 * SC - 2, YIED - 8 * SC - 2, xIED + 12 * SC + 2, YIED + 8 * SC + 2);
        addHit(iedID, box.left, box.top, box.right, box.bottom);
        addHit(vtID, std::min(xVT + 10 * dir, sec.x), YLINE + 4, std::max(xVT + 10 * dir, sec.x), vtBottom + 4);
        addHit(ctID, xCT - 14, YLINE - 12, xCT + 14, YLINE + 12);
    }

    void layoutAndDraw(bool drawIt)
    {
        _hits.clear();
        if (!_model)
            return;
        //Hit-test order: _hits is searched from the end, so add the large items first
        const XmlDoc& d = _model->doc();
        //energized parts in the text colour, the rest in 50 % gray
        bool netEn = _model->networkEnergized(_tView);
        td::ColorID txt = netEn ? td::ColorID::SysText : td::ColorID::Gray;

        //line (drawn below everything)
        int xl = d.find("Line");
        double ySC = YLINE;
        const Element* sc = _model->findElement("SC");
        bool scIn = sc && _model->isInService(*sc);
        double xSC = xAt(_model->seriesCompPosition());
        //the line runs from the CT at the left terminal to the CT at the right terminal
        gui::Point lineL = pin(":ct", 1, XBL + XCT, YLINE);
        gui::Point lineR = pin(":ct", 0, XBR - XCT, YLINE);
        if (drawIt)
        {
            if (scIn)
            {
                wire(lineL, pin(":seriesCap", 0, xSC, YLINE), txt, 2.5f);
                wire(pin(":seriesCap", 1, xSC, YLINE), lineR, txt, 2.5f);
            }
            else
                wire(lineL, lineR, txt, 2.5f);
            td::String buf;
            buf.format("%s  %g kV  %g km  (%s)", d.attr(xl, "id", "LINE").c_str(), d.attrD(xl, "kV_ll", 0), _model->lineLength(), d.attr(xl, "model", "sequence").c_str());
            gui::DrawableString::draw(buf, gui::Rect((XBL + XBR) / 2 - 170, YLINE - 128, (XBL + XBR) / 2 + 170, YLINE - 108), gui::Font::ID::SystemBold, txt, td::TextAlignment::Center);
            //km ticks
            for (int k = 0; k <= 4; ++k)
            {
                double km = _model->lineLength() * k / 4;
                double x = xAt(km);
                line(x, YLINE + 4, x, YLINE + 9, td::ColorID::Gray, 1);
                buf.format("%g", km);
                if (k > 0 && k < 4)
                    textCentered(buf, x, YLINE + 9, td::ColorID::Gray, gui::Font::ID::SystemSmallest);
            }
        }
        addHit(_model->findElement("LINE") ? td::String("LINE") : d.attr(xl, "id", "LINE"), XBL + 20, YLINE - 12, XBR - 20, YLINE + 12);

        //buses
        if (drawIt)
        {
            //which moment the switch states (and the colours) belong to: centred above the line, between the
            //busbars, 10 points below their top
            td::String tb;
            tb.format("%s %g ms  (switch states at that time%s)", gui::tr("viewTime").c_str(), std::round(_tView * 100) / 100,
                      netEn ? "" : "; no source connected, network de-energized");
            text(tb, gui::Rect(XBL + 10, YBUS0 + 10, XBR - 10, YBUS0 + 30), td::ColorID::SysText, gui::Font::ID::SystemBold);
            line(XBL, YBUS0, XBL, YBUS1, txt, 5);
            line(XBR, YBUS0, XBR, YBUS1, txt, 5);
            textCentered("Terminal 1", XBL, YBUS0 - 22, txt, gui::Font::ID::SystemSmallerBold);
            textCentered("Terminal 2", XBR, YBUS0 - 22, txt, gui::Font::ID::SystemSmallerBold);
            const PowerFlow& pf = _model->powerFlow();
            if (pf.valid)
            {
                td::ColorID c = pf.stale ? td::ColorID::Gray : td::ColorID::DodgerBlue;
                td::String vb;
                vb.format("%.4f pu%s", pf.V_left, pf.stale ? " (old)" : "");
                textCentered(vb, XBL, YBUS1 + 18, c, gui::Font::ID::SystemSmaller);
                vb.format("%.4f pu%s", pf.V_right, pf.stale ? " (old)" : "");
                textCentered(vb, XBR, YBUS1 + 18, c, gui::Font::ID::SystemSmaller);
            }
        }

        //measurement chain at both terminals: CT in the line, VT from the line to ground, IED fed by both
        for (const Element& e : _model->elements())
            if (e.kind == Kind::CT)
                drawMeasurement(isRight(e.side), netEn, drawIt);

        //series compensation
        if (sc)
        {
            const gui::SymbolDrawingAttribs* at = (scIn && netEn) ? _on : _grey;
            double y = scIn ? YLINE : YLINE - 36;
            if (drawIt)
            {
                if (!scIn)
                {
                    //bypassed: drawn above the line, its pins joined to the line by dotted leads
                    gui::Point a = pin(":seriesCap", 0, xSC, y), b = pin(":seriesCap", 1, xSC, y);
                    line(a.x, YLINE, a.x, a.y, td::ColorID::Gray, 1, td::LinePattern::Dot);
                    line(b.x, YLINE, b.x, b.y, td::ColorID::Gray, 1, td::LinePattern::Dot);
                }
                _seriesCap.draw(xSC, y, 0, at, SC);
                int xsc = _model->xmlOf(*sc);
                td::String buf;
                buf.format(scIn ? "SC %g%%" : "SC %g%% (off)", d.attrD(xsc, "degree_pct", 0));
                textCentered(buf, xSC, y + 16, scIn ? txt : td::ColorID::Gray);
            }
            addHit("SC", xSC - 34, y - 36, xSC + 34, y + 16);
        }

        //surge arresters at the bus bottoms
        for (const Element& e : _model->elements())
        {
            if (e.kind != Kind::Arrester)
                continue;
            double x = isRight(e.side) ? XBR : XBL;
            bool inS = _model->isInService(e);
            if (drawIt)
            {
                line(x, YBUS1, x, YBUS1 + 10, inS ? txt : td::ColorID::Gray);
                _arrester.draw(x, YBUS1 + 10, (float) (M_PI / 2), attribsFor(inS && netEn), SC);
                text(inS ? "SA" : "SA (off)", x + 14, YBUS1 + 40, inS ? txt : td::ColorID::Gray);
            }
            addHit(e.id, x - 16, YBUS1 + 8, x + 16, YBUS1 + 85);
        }

        //sources
        for (const Element& e : _model->elements())
        {
            if (e.kind == Kind::Generator || e.kind == Kind::IBR || e.kind == Kind::Load)
            {
                if (drawIt)
                    drawChain(e);
                else
                {
                    addChainHits(e);   //hits of the chain without drawing
                }
            }
        }

        //fault: marker, resistor branch (S7) and arc branch (S8)
        const Element* fe = _model->findElement("FAULT");
        if (fe)
        {
            //drawn at its location, but kept clear of the VT/CVT blocks at both line ends (the marker shows the
            //location only roughly near the ends; the label gives the exact distance)
            double xf = xAt(_model->faultLocation());
            xf = std::max(xf, XBL + XVT + 60);
            xf = std::min(xf, XBR - XVT - 150);
            double yN = YLINE + 52;
            if (drawIt)
            {
                _fault.draw(xf, YLINE + 2, 0, netEn ? _on : _grey, SC);
                line(xf, YLINE + 40, xf, yN, txt, 1.5f);
                line(xf - 34, yN, xf + 34, yN, txt, 1.5f);
                td::String buf;
                buf.format("%s at %g km", _model->faultType().c_str(), _model->faultLocation());
                text(buf, xf + 16, YLINE + 28, netEn ? td::ColorID::SysText : td::ColorID::Gray, gui::Font::ID::SystemSmallerBold);
            }
            addHit("FAULT", xf - 14, YLINE - 4, xf + 16, YLINE + 46);
            for (const Element& s : _model->elements())
            {
                if (s.kind != Kind::Switch || !isFault(s.owner))
                    continue;
                double x = (s.slot == 0) ? xf - 34 : xf + 34;
                double ySw = yN + 34;
                bool inS = _model->isInService(s);
                bool enB = _model->isEnergized(s, _tView);   //branch with its switch
                if (drawIt)
                {
                    const float rv = (float) (M_PI / 2);   //vertical: pin 0 on top
                    td::ColorID cb = enB ? txt : td::ColorID::Gray;
                    wire(gui::Point(x, yN), pin(":brkClosed", 0, x, ySw, rv), cb);
                    drawSwitch(s, x, ySw, rv);
                    wire(pin(":brkClosed", 1, x, ySw, rv), pin(s.slot == 0 ? ":resistor" : ":arc", 0, x, ySw + 30, rv), cb);
                    if (s.slot == 0)
                        _resistor.draw(x, ySw + 30, (float) (M_PI / 2), attribsFor(enB), SC);
                    else
                        _arc.draw(x, ySw + 30, (float) (M_PI / 2), attribsFor(enB), SC);
                    const char* nm = s.slot == 0 ? "R" : "arc";
                    int f = d.find("Fault");
                    if (s.slot == 0)
                    {
                        td::String buf;
                        buf.format("R %g Ohm", d.attrD(d.child(f, "Resistor"), "R_ohm", 0));
                        text(buf, x + 12, ySw + 50, enB ? txt : td::ColorID::Gray);
                    }
                    else
                    {
                        td::String m;
                        m.format("%s%s", d.attr(d.child(f, "Arc"), "model", nm).c_str(), inS ? "" : " (off)");
                        text(m, x + 12, ySw + 50, enB ? txt : td::ColorID::Gray);
                    }
                }
                else
                    addHit(s.id, x - 18, ySw - 18, x + 18, ySw + 18);
            }
        }
    }

    bool getModelSize(gui::Size& modelSize) const override
    {
        modelSize.width = XBR + 380;
        modelSize.height = YBUS1 + 120;
        return true;
    }

    void onDraw(const gui::Rect&) override
    {
        layoutAndDraw(true);
        for (const Hit& h : _hits)
        {
            if (h.id == _selected)
            {
                gui::Shape::drawSelectionRect(h.r);
                break;
            }
        }
    }

    const Element* hitTest(const gui::Point& pt)
    {
        layoutAndDraw(false);
        for (size_t i = _hits.size(); i > 0; --i)
        {
            const Hit& h = _hits[i - 1];
            if (h.r.contains(pt))
                return _model->findElement(h.id);
        }
        return nullptr;
    }

    void onPrimaryButtonPressed(const gui::InputDevice& inputDevice) override
    {
        gui::ViewportCanvas::onPrimaryButtonPressed(inputDevice);
        if (!_model)
            return;
        const Element* e = hitTest(inputDevice.getModelPoint());
        td::String newSel = e ? e->id : td::String();
        if (newSel != _selected)
        {
            _selected = newSel;
            reDraw();
            if (_onSelect)
                _onSelect(e);
        }
        setFocus();
    }

    void onPrimaryButtonDblClick(const gui::InputDevice& inputDevice) override
    {
        if (!_model)
            return;
        const Element* e = hitTest(inputDevice.getModelPoint());
        if (e && e->kind == Kind::Switch)
        {
            _model->setInitialClosed(e->id, !_model->initialClosed(e->id));
            reDraw();
            if (_onModelChanged)
                _onModelChanged();
            return;
        }
        gui::ViewportCanvas::onPrimaryButtonDblClick(inputDevice);
    }

public:
    NetworkCanvas()
    : _gen(":gen"), _asGen(":asGen"), _xfmr(":xfmr"), _wyeGnd(":wyeGnd"), _wye(":wye"), _delta(":delta")
    , _brkClosed(":brkClosed"), _brkOpen(":brkOpen"), _load(":load"), _resistor(":resistor")
    , _battery(":battery"), _dcGen(":dcGen"), _pv(":pv")
    , _ibr(":ibr"), _arrester(":arrester"), _seriesCap(":seriesCap"), _fault(":fault"), _arc(":arc"), _ied(":ied")
    , _ct(":ct"), _vt(":vt"), _cvt(":cvt"), _vtM(":vtM"), _cvtM(":cvtM")
    {
        for (int i = 0; i < NGROUPS; ++i)
        {
            _grey[i].lineColor = td::ColorID::Gray;   //50 % gray: not energized or not in service
            _grey[i].overideLineColor = 1;
            _on[i].lineColor = td::ColorID::SysText;
            _on[i].overideLineColor = 1;
            _faultSw[i].lineColor = td::ColorID::DarkRed;
            _faultSw[i].overideLineColor = 1;
        }
        setClipsToBounds(gui::ClipMode::Right);
    }

    //time whose switch states are drawn (start of the visible timeline window, or the time clicked on its scale)
    void setViewTime(double tMs)
    {
        if (tMs == _tView)
            return;
        _tView = tMs;
        reDraw();
    }

    double getViewTime() const { return _tView; }

    void setModel(NetworkModel* model)
    {
        _model = model;
        _selected = td::String();
        reDraw();
    }

    void onSelect(const std::function<void(const Element*)>& fn) { _onSelect = fn; }
    void onModelChanged(const std::function<void()>& fn) { _onModelChanged = fn; }

    void clearSelection()
    {
        if (!_selected.isEmpty())
        {
            _selected = td::String();
            reDraw();
        }
    }

    void select(const td::String& id)
    {
        _selected = id;
        reDraw();
    }

    const td::String& getSelectedID() const { return _selected; }
};
