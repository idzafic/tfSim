//
//  TFSimGUI - one plot tab: the phase voltages (kV) or the phase currents (kA) of one line terminal.
//  Four tabs per configuration (LEFT u, LEFT i, RIGHT u, RIGHT i). A tab is reused: solving the same
//  configuration again replaces its curves.
//
#pragma once
#include <gui/View.h>
#include <gui/VerticalLayout.h>
#include <gui/plot/View.h>
#include <gui/Font.h>
#include <td/String.h>
#include <vector>
#include "Comtrade.h"

class TerminalPlotView : public gui::View
{
    static gui::Font* font()
    {
        static gui::Font* s_font = nullptr;
        if (!s_font)
        {
            s_font = new gui::Font();
            s_font->create("Arial", 11, gui::Font::Style::Normal, gui::Font::Unit::Point);
        }
        return s_font;
    }

protected:
    gui::VerticalLayout _vl;
    gui::plot::View _plot;
    td::String _configFile;   //network file the plot belongs to
    td::String _terminal;     //LEFT or RIGHT
    bool _voltage;             //true: voltages, false: currents

    static td::ColorID phaseColor(const td::String& ph, size_t k)
    {
        if (ph.compareConstStr("A")) return td::ColorID::Red;
        if (ph.compareConstStr("B")) return td::ColorID::Green;
        if (ph.compareConstStr("C")) return td::ColorID::Blue;
        static const td::ColorID c[] = {td::ColorID::Red, td::ColorID::Green, td::ColorID::Blue, td::ColorID::DarkOrange};
        return c[k % 4];
    }

    static void fill(gui::plot::View& pv, const Comtrade& ct, bool voltage, const td::String& title)
    {
        pv.reset();
        std::vector<double> x(ct.tMs.begin(), ct.tMs.end());
        size_t k = 0;
        size_t nPlots = 0;
        for (const ComtradeChannel& ch : ct.analog)
            if ((ch.unit.compareConstStr("V") || ch.unit.compareConstStr("kV")) == voltage)
                ++nPlots;
        pv.reservePlots(nPlots, 0, 0, 0, 0, 1);
        for (const ComtradeChannel& ch : ct.analog)
        {
            bool isV = (ch.unit.compareConstStr("V") || ch.unit.compareConstStr("kV"));
            if (isV != voltage)
                continue;
            double scale = 1e-3;
            if (ch.unit.compareConstStr("kV") || ch.unit.compareConstStr("kA"))
                scale = 1;
            std::vector<double> y(ch.values.size());
            for (size_t i = 0; i < y.size(); ++i)
                y[i] = ch.values[i] * scale;
            pv.addFunction(x.data(), y.data(), std::min(x.size(), y.size()), phaseColor(ch.phase, k++), 1.5f,
                           gui::plot::View::Pattern(td::LinePattern::Solid), ch.name);
        }
        pv.setxAxisName(td::String("t (ms)"), false);
        pv.setyAxisName(title, false);
        pv.showLegend(true);
        pv.showAsInitial();
        pv.reDraw();
    }

public:
    TerminalPlotView(const td::String& configFile, const td::String& terminal, bool voltage)
    : _vl(1)
    , _plot(font(), font(), td::ColorScheme::Auto)
    , _configFile(configFile)
    , _terminal(terminal)
    , _voltage(voltage)
    {
        setMargins(0, 0, 0, 0);
        _vl << _plot;
        setLayout(&_vl);
    }

    const td::String& getConfigFile() const { return _configFile; }
    const td::String& getTerminal() const { return _terminal; }
    bool isVoltage() const { return _voltage; }

    void setData(const Comtrade& ct)
    {
        fill(_plot, ct, _voltage, _voltage ? "u (kV)" : "i (kA)");
    }
};
