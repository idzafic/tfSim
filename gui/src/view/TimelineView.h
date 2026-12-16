//
//  TFSimGUI - scenario editor: one lane per switch over the run duration.
//  Filled bar = closed, empty = open. Click on a lane adds a toggle (1 ms grid), drag moves it,
//  right click deletes it. Exact times are typed in the switch properties or in the toggle list below.
//
#pragma once
#include <gui/Canvas.h>
#include <gui/View.h>
#include <gui/Shape.h>
#include <gui/DrawableString.h>
#include <gui/VerticalLayout.h>
#include <gui/HorizontalLayout.h>
#include <gui/LineEdit.h>
#include <gui/Label.h>
#include <gui/Button.h>
#include <gui/Slider.h>
#include <gui/Application.h>
#include <functional>
#include <algorithm>
#include <cmath>
#include <cstdio>
#include "../model/NetworkModel.h"
#include "RangeScroller.h"

class TimelineCanvas : public gui::Canvas
{
public:
    static constexpr double LBLW = 92;   //label column (stays in place while scrolling)
    static constexpr double AXISH = 26;  //time axis
    static constexpr double LANEH = 22; //lane height when the canvas is high enough
    static constexpr double MINLANEH = 14;
    static constexpr double RMARGIN = 24;
    static constexpr double MINSPAN = 2; //smallest visible window, ms
protected:
    NetworkModel* _model = nullptr;
    gui::Size _sz{600, 240};
    double _t0 = 0;          //start of the visible window, ms
    double _span = 0;        //visible window, ms (0: whole simulation)
    double _laneH = LANEH;   //lane height in use: smaller lanes when the canvas is lower than minHeight
    double _tView = 0;       //time whose switch states the network shows
    bool _scrubbing = false; //mouse held on the time scale
    std::function<void(double)> _onViewTime;
    int _dragIdx = -1;       //index into the toggle list while dragging
    int _selIdx = -1;
    bool _dragged = false;
    std::function<void()> _onChanged;
    std::function<void()> _onViewChanged;
    std::function<void(const td::String&)> _onSwitchPicked;
    std::function<void(const td::String&)> _onError;

    std::vector<td::String> lanes() const
    {
        return _model ? _model->switchIds() : std::vector<td::String>();
    }

    double tMax() const
    {
        double d = _model ? _model->duration() : 100;
        return d > 0 ? d : 100;
    }

    double span() const
    {
        double T = tMax();
        return (_span <= 0 || _span >= T) ? T : _span;
    }

    double plotW() const
    {
        double w = _sz.width - LBLW - RMARGIN;
        return w < 50 ? 50 : w;
    }

    void clampView()
    {
        double T = tMax();
        if (_span >= T)
            _span = 0;
        double sp = span();
        if (_t0 > T - sp) _t0 = T - sp;
        if (_t0 < 0) _t0 = 0;
    }

    void setViewTimeInt(double t)
    {
        if (t == _tView)
            return;
        _tView = t;
        if (_onViewTime)
            _onViewTime(_tView);
    }

    //the window moved or changed: the network shows the start of the visible window again
    void viewChanged()
    {
        clampView();
        setViewTimeInt(_t0);
        reDraw();
        if (_onViewChanged)
            _onViewChanged();
    }

    double xOf(double tMs) const
    {
        return LBLW + (tMs - _t0) / span() * plotW();
    }

    double tOf(double x) const
    {
        double t = _t0 + (x - LBLW) / plotW() * span();
        if (t < 0) t = 0;
        if (t > tMax()) t = tMax();
        return t;
    }

    //click and drag resolution: 1 ms, finer when zoomed in
    double snap(double t) const
    {
        double q = span() > 50 ? 1.0 : (span() > 5 ? 0.1 : 0.01);
        return std::round(t / q) * q;
    }

    int laneAt(double y) const
    {
        if (y < AXISH)
            return -1;
        int k = (int) ((y - AXISH) / _laneH);
        if (k >= (int) lanes().size())
            return -1;
        return k;
    }

    //toggle near point, -1 if none
    int toggleAt(const gui::Point& pt) const
    {
        int lane = laneAt(pt.y);
        if (lane < 0 || pt.x < LBLW)
            return -1;
        td::String sw = lanes()[(size_t) lane];
        const auto& tg = _model->toggles();
        int best = -1;
        double bestD = 6;
        for (size_t i = 0; i < tg.size(); ++i)
        {
            if (tg[i].sw != sw)
                continue;
            double d = std::fabs(xOf(tg[i].tMs) - pt.x);
            if (d <= bestD)
            {
                bestD = d;
                best = (int) i;
            }
        }
        return best;
    }

    void onResize(const gui::Size& newSize) override
    {
        _sz = newSize;
        reDraw();
    }

    //two finger scroll / mouse wheel pans the time axis
    bool onScroll(const gui::InputDevice& inputDevice) override
    {
        if (!_model || span() >= tMax())
            return true;
        const gui::Point& d = inputDevice.getScrollDelta();
        double dx = std::fabs(d.x) > std::fabs(d.y) ? d.x : d.y;
        _t0 -= dx / plotW() * span();
        viewChanged();
        return true;
    }

    //pinch zooms around the cursor
    bool onZoom(const gui::InputDevice& inputDevice) override
    {
        double sc = inputDevice.getScale();
        if (!_model || sc <= 0)
            return true;
        double tc = tOf(inputDevice.getModelPoint().x);
        double sp = span() / sc;
        if (sp < MINSPAN) sp = MINSPAN;
        double f = (tc - _t0) / span();
        _span = sp;
        _t0 = tc - f * sp;
        viewChanged();
        return true;
    }

    void onDraw(const gui::Rect&) override
    {
        getSize(_sz);
        gui::Shape::drawRect(gui::Rect(0, 0, _sz.width, _sz.height), td::ColorID::SysCtrlBack);
        if (!_model)
            return;
        clampView();
        auto ls = lanes();
        //every switch keeps a visible bar: the lanes shrink when the splitter leaves less than minHeight
        _laneH = LANEH;
        if (!ls.empty() && _sz.height < minHeight(ls.size()))
            _laneH = std::max(MINLANEH, (_sz.height - AXISH - 6) / ls.size());
        double T = tMax();
        double sp = span();
        double tEnd = _t0 + sp;
        double xL = LBLW, xR = LBLW + plotW();
        //axis with a "nice" step
        double rawStep = sp / 10;
        double p10 = std::pow(10.0, std::floor(std::log10(rawStep)));
        double step = p10;
        for (double m : {1.0, 2.0, 5.0, 10.0})
            if (m * p10 >= rawStep) { step = m * p10; break; }
        double yBottom = AXISH + _laneH * ls.size();
        td::String buf;
        for (double t = std::ceil(_t0 / step - 1e-9) * step; t <= tEnd + 1e-9; t += step)
        {
            double x = xOf(t);
            gui::Shape::drawLine(gui::Point(x, AXISH - 4), gui::Point(x, yBottom), td::ColorID::LightGray, 1, td::LinePattern::Dot);
            buf.format("%g", std::round(t / step) * step);
            gui::Rect r(x - 30, 4, x + 30, AXISH - 4);
            gui::DrawableString::draw(td::String(buf), r, gui::Font::ID::SystemSmallest, td::ColorID::SysText, td::TextAlignment::Center);
        }

        const auto& tg = _model->toggles();
        for (size_t k = 0; k < ls.size(); ++k)
        {
            const td::String& sw = ls[k];
            const Element* el = _model->findElement(sw);
            bool inS = el ? _model->isInService(*el) : true;
            double y0 = AXISH + _laneH * k;
            double yc = y0 + _laneH / 2;
            if (k % 2 == 1)
                gui::Shape::drawRect(gui::Rect(0, y0, _sz.width, y0 + _laneH), 0.05f, td::ColorID::SysText);

            //bar segments, clipped to the visible window
            std::vector<double> times;
            for (const Toggle& t : tg)
                if (t.sw == sw && t.tMs <= T)
                    times.push_back(t.tMs);
            bool closed = _model->initialClosed(sw);
            double tPrev = 0;
            times.push_back(T);
            td::ColorID fill = inS ? (el && el->owner.compareConstStr("FAULT") ? (gui::Application::isDarkMode() ? td::ColorID::LightCoral : td::ColorID::DarkRed) : td::ColorID::SeaGreen) : td::ColorID::LightGray;
            for (double t : times)
            {
                double a = std::max(tPrev, _t0), b = std::min(t, tEnd);
                if (b > a)
                {
                    gui::Rect r(xOf(a), yc - 6, xOf(b), yc + 6);
                    if (r.width() > 0.5)
                    {
                        if (closed)
                            gui::Shape::drawRect(r, fill, td::ColorID::SysText, 1);
                        else
                            gui::Shape::drawRect(r, td::ColorID::Gray, 1, td::LinePattern::Dot);
                    }
                }
                closed = !closed;
                tPrev = t;
            }
        }
        //toggle marks
        for (size_t i = 0; i < tg.size(); ++i)
        {
            if (tg[i].tMs < _t0 - 1e-9 || tg[i].tMs > tEnd + 1e-9)
                continue;
            int lane = -1;
            for (size_t k = 0; k < ls.size(); ++k)
                if (ls[k] == tg[i].sw)
                    lane = (int) k;
            if (lane < 0)
                continue;
            double x = xOf(tg[i].tMs);
            double y0 = AXISH + _laneH * lane;
            td::ColorID clr = ((int) i == _selIdx) ? td::ColorID::Blue : td::ColorID::DarkOrange;
            gui::Shape::drawLine(gui::Point(x, y0 + 1), gui::Point(x, y0 + _laneH - 1), clr, ((int) i == _selIdx) ? 3.0f : 2.0f);
            if ((int) i == _selIdx)
            {
                buf.format("%g ms", tg[i].tMs);
                gui::DrawableString::draw(buf, gui::Point(x + 4, y0 - 1), gui::Font::ID::SystemSmallestBold, td::ColorID::Blue);
            }
        }
        //toggles outside the window: small arrows at the edges
        for (size_t k = 0; k < ls.size(); ++k)
        {
            bool before = false, after = false;
            for (const Toggle& t : tg)
                if (t.sw == ls[k])
                {
                    before |= t.tMs < _t0 - 1e-9;
                    after |= t.tMs > tEnd + 1e-9;
                }
            double yc = AXISH + _laneH * k + _laneH / 2;
            if (before)
                gui::DrawableString::draw(td::String("\u25C0"), gui::Rect(xL + 1, yc - 8, xL + 13, yc + 8), gui::Font::ID::SystemSmallest, td::ColorID::DarkOrange, td::TextAlignment::Left);
            if (after)
                gui::DrawableString::draw(td::String("\u25B6"), gui::Rect(xR - 1, yc - 8, xR + 11, yc + 8), gui::Font::ID::SystemSmallest, td::ColorID::DarkOrange, td::TextAlignment::Left);
        }
        //time whose switch states the network shows
        if (_tView >= _t0 - 1e-9 && _tView <= tEnd + 1e-9)
        {
            double xv = xOf(_tView);
            gui::Shape::drawLine(gui::Point(xv, AXISH - 2), gui::Point(xv, yBottom), td::ColorID::DodgerBlue, _scrubbing ? 2.0f : 1.0f);
            gui::Shape::drawRect(gui::Rect(xv - 4, AXISH - 7, xv + 4, AXISH - 1), td::ColorID::DodgerBlue, td::ColorID::DodgerBlue, 1);
            if (_scrubbing)
            {
                buf.format("%g ms", std::round(_tView * 100) / 100);
                gui::DrawableString::draw(buf, gui::Point(xv + 5, 2), gui::Font::ID::SystemSmallestBold, td::ColorID::DodgerBlue);
            }
        }
        //label column on top (does not scroll)
        gui::Shape::drawRect(gui::Rect(0, 0, LBLW, yBottom + 2), td::ColorID::SysCtrlBack);
        gui::DrawableString::draw(td::String("t / ms"), gui::Point(6, 6), gui::Font::ID::SystemSmallest, td::ColorID::Gray);
        for (size_t k = 0; k < ls.size(); ++k)
        {
            const Element* el = _model->findElement(ls[k]);
            bool inS = el ? _model->isInService(*el) : true;
            double y0 = AXISH + _laneH * k;
            if (k % 2 == 1)
                gui::Shape::drawRect(gui::Rect(0, y0, LBLW, y0 + _laneH), 0.05f, td::ColorID::SysText);
            td::String lbl = ls[k];
            if (el)
            {
                bool fault = el->owner.compareConstStr("FAULT");
                lbl.format("%s  %s", ls[k].c_str(), fault ? (el->slot == 0 ? "fault R" : "fault arc") : el->owner.c_str());
            }
            gui::DrawableString::draw(lbl, gui::Point(6, y0 + 3), gui::Font::ID::SystemSmaller, inS ? td::ColorID::SysText : td::ColorID::Gray);
        }
        gui::Shape::drawLine(gui::Point(LBLW, AXISH), gui::Point(LBLW, yBottom), td::ColorID::Gray, 1);
        //end of the simulation
        if (T <= tEnd + 1e-9)
            gui::Shape::drawLine(gui::Point(xOf(T), AXISH - 4), gui::Point(xOf(T), yBottom), td::ColorID::Gray, 1);
    }

    void changed()
    {
        reDraw();
        if (_onChanged)
            _onChanged();
    }

    void onPrimaryButtonPressed(const gui::InputDevice& inputDevice) override
    {
        if (!_model)
            return;
        const gui::Point& pt = inputDevice.getModelPoint();
        _dragged = false;
        //click (and hold) on the time scale: the network shows the switch states at that time
        if (pt.y < AXISH && pt.x >= LBLW)
        {
            _scrubbing = true;
            setViewTimeInt(snap(tOf(pt.x)));
            reDraw();
            return;
        }
        int idx = toggleAt(pt);
        if (idx >= 0)
        {
            _dragIdx = idx;
            _selIdx = idx;
            reDraw();
            if (_onSwitchPicked)
                _onSwitchPicked(_model->toggles()[(size_t) idx].sw);
            return;
        }
        int lane = laneAt(pt.y);
        if (lane < 0 || pt.x < LBLW)
        {
            if (lane >= 0 && _onSwitchPicked)
                _onSwitchPicked(lanes()[(size_t) lane]);
            return;
        }
        double t = snap(tOf(pt.x));
        td::String sw = lanes()[(size_t) lane];
        if (!_model->isSwitchUsable(sw))
        {
            if (_onError)
                _onError(_model->notInServiceMessage(sw));
            return;
        }
        auto tg = _model->toggles();
        tg.push_back({sw, t});
        _model->setToggles(tg);
        //select the new one
        const auto& now = _model->toggles();
        for (size_t i = 0; i < now.size(); ++i)
            if (now[i].sw == sw && now[i].tMs == t)
                _selIdx = (int) i;
        _dragIdx = _selIdx;
        changed();
        if (_onSwitchPicked)
            _onSwitchPicked(sw);
    }

    void onCursorDragged(const gui::InputDevice& inputDevice) override
    {
        if (_scrubbing)
        {
            setViewTimeInt(snap(tOf(inputDevice.getModelPoint().x)));
            reDraw();
            return;
        }
        if (!_model || _dragIdx < 0 || _dragIdx >= (int) _model->toggles().size())
            return;
        double t = snap(tOf(inputDevice.getModelPoint().x));
        auto tg = _model->toggles();
        if (tg[(size_t) _dragIdx].tMs == t)
            return;
        td::String sw = tg[(size_t) _dragIdx].sw;
        tg[(size_t) _dragIdx].tMs = t;
        _model->setToggles(tg);   //sorts; find the moved toggle again
        const auto& now = _model->toggles();
        for (size_t i = 0; i < now.size(); ++i)
            if (now[i].sw == sw && now[i].tMs == t)
                _dragIdx = (int) i;
        _selIdx = _dragIdx;
        _dragged = true;
        reDraw();
    }

    void onPrimaryButtonReleased(const gui::InputDevice&) override
    {
        if (_scrubbing)
        {
            _scrubbing = false;
            reDraw();
            return;
        }
        if (_dragged)
            changed();
        _dragIdx = -1;
        _dragged = false;
    }

    void onSecondaryButtonPressed(const gui::InputDevice& inputDevice) override
    {
        if (!_model)
            return;
        int idx = toggleAt(inputDevice.getModelPoint());
        if (idx < 0)
            return;
        auto tg = _model->toggles();
        td::String sw = tg[(size_t) idx].sw;
        tg.erase(tg.begin() + idx);
        _model->setToggles(tg);
        _selIdx = -1;
        changed();
        if (_onSwitchPicked)
            _onSwitchPicked(sw);
    }

public:
    TimelineCanvas()
    : gui::Canvas({gui::InputDevice::Event::PrimaryClicks, gui::InputDevice::Event::SecondaryClicks, gui::InputDevice::Event::CursorDrag, gui::InputDevice::Event::Zoom})
    {
        enableResizeEvent(true);
        registerForScrollEvents();
    }

    //visible window: zoom factor > 1 shows less time, fit shows the whole simulation
    void zoom(double factor)
    {
        double sp = span();
        double tc = _t0 + sp / 2;
        sp /= factor;
        if (sp < MINSPAN) sp = MINSPAN;
        _span = sp;
        _t0 = tc - sp / 2;
        viewChanged();
    }

    void fit()
    {
        _span = 0;
        _t0 = 0;
        viewChanged();
    }

    //position of the window as 0..1 of the scrollable range
    double position() const
    {
        double r = tMax() - span();
        return r > 0 ? _t0 / r : 0;
    }

    void setPosition(double p)
    {
        double r = tMax() - span();
        _t0 = r > 0 ? p * r : 0;
        clampView();
        reDraw();
    }

    bool isZoomed() const { return span() < tMax(); }
    double totalTime() const { return tMax(); }
    double viewTime() const { return _tView; }
    void onViewTime(const std::function<void(double)>& fn) { _onViewTime = fn; }

    //moves the window so that it starts at t0 (used by the RangeScroller)
    void setStart(double t0)
    {
        _t0 = t0;
        viewChanged();
    }

    //smallest height that shows the time scale and all switch lanes (full lane height)
    static double minHeight(size_t nLanes)
    {
        return AXISH + LANEH * nLanes + 10;
    }
    size_t laneCount() const { return lanes().size(); }
    double visibleStart() const { return _t0; }
    double visibleSpan() const { return span(); }
    void onViewChanged(const std::function<void()>& fn) { _onViewChanged = fn; }

    void setModel(NetworkModel* model)
    {
        _model = model;
        _selIdx = -1;
        _t0 = 0;
        _span = 0;
        _tView = 0;
        reDraw();
    }

    void onChanged(const std::function<void()>& fn) { _onChanged = fn; }
    void onSwitchPicked(const std::function<void(const td::String&)>& fn) { _onSwitchPicked = fn; }
    void onError(const std::function<void(const td::String&)>& fn) { _onError = fn; }

    void refresh()
    {
        if (_model && _selIdx >= (int) _model->toggles().size())
            _selIdx = -1;
        viewChanged();   //the duration may have changed
    }
};

//timeline with its controls; it receives the position changes of the range scroller
class TimelineView : public gui::View, public IRangeScrollConsumer
{
protected:
    gui::VerticalLayout _vl;
    gui::HorizontalLayout _hl;   //one row: toggle list, zoom buttons, time scroll
    TimelineCanvas _canvas;
    gui::Button _btnOut;
    gui::Button _btnIn;
    gui::Button _btnFit;
    RangeScroller _scroll;   //visible window of the timeline inside the whole simulation
    gui::Label _window;
    gui::Label _lbl;
    gui::LineEdit _edit;
    NetworkModel* _model = nullptr;
    std::function<void()> _onChanged;
    std::function<void(const td::String&)> _onError;

    void updateScroll()
    {
        td::String lbl;
        lbl.format("0 - %g ms", _canvas.totalTime());
        _scroll.setLabel(lbl);
        _scroll.setWindow(_canvas.totalTime(), _canvas.visibleStart(), _canvas.visibleSpan());
        td::String buf;
        buf.format("%g - %g ms", std::round(_canvas.visibleStart() * 100) / 100,
                   std::round((_canvas.visibleStart() + _canvas.visibleSpan()) * 100) / 100);
        _window.setTitle(buf);
    }

    //called directly by the scroller on every move: the timeline (and the network time) follow at once
    void onRangeScroll(RangeScroller*, double newStart, bool) override
    {
        _canvas.setStart(newStart);
    }

    bool onClick(gui::Button* pBtn) override
    {
        if (pBtn == &_btnIn)
            _canvas.zoom(2);
        else if (pBtn == &_btnOut)
            _canvas.zoom(0.5);
        else if (pBtn == &_btnFit)
            _canvas.fit();
        else
            return false;
        return true;
    }


    bool onFinishEdit(gui::LineEdit* pCtrl) override
    {
        if (pCtrl != &_edit || !_model)
            return false;
        td::String txt = _edit.getText();
        if (txt == _model->tripsText())
            return true;
        td::String err;
        if (!_model->setTripsText(txt, &err))
        {
            if (_onError)
                _onError(err);
            return true;
        }
        _canvas.refresh();
        _edit.setText(_model->tripsText(), false);
        if (_onChanged)
            _onChanged();
        return true;
    }

public:
    TimelineView()
    : _vl(3)
    , _hl(6)
    , _btnOut("\u2212", gui::tr("zoomOutTT"))
    , _btnIn("+", gui::tr("zoomInTT"))
    , _btnFit(gui::tr("zoomFit"), gui::tr("zoomFitTT"))
    , _lbl(gui::tr("toggleList"))
    , _edit(gui::tr("toggleListTT"), gui::LineEdit::Messages::Send)
    {
        _scroll.setConsumer(this);
        _scroll.setTrackMargins(TimelineCanvas::LBLW, TimelineCanvas::RMARGIN);   //lines up with the time axis
        _hl << _lbl << _edit << _btnOut << _btnIn << _btnFit << _window;
        _vl << _canvas << _scroll;
        _vl.appendLayout(_hl);
        //the time scale and all eight switch lanes are visible from the start
        _canvas.setSizeLimits(0, gui::Control::Limit::None, (td::UINT2) TimelineCanvas::minHeight(8), gui::Control::Limit::UseAsMin);
        _canvas.onViewChanged([this]() { updateScroll(); });
        setLayout(&_vl);
        _canvas.onError([this](const td::String& e) { if (_onError) _onError(e); });
        _canvas.onChanged([this]()
        {
            if (_model)
                _edit.setText(_model->tripsText(), false);
            if (_onChanged)
                _onChanged();
        });
    }

    void setModel(NetworkModel* model)
    {
        _model = model;
        _canvas.setModel(model);
        setCanvasMinHeight();
        refresh();
    }

    //the canvas is at least as high as the time scale plus one full lane for each switch (eight in Figure 1)
    void setCanvasMinHeight()
    {
        size_t n = std::max<size_t>(8, _canvas.laneCount());
        _canvas.setSizeLimits(0, gui::Control::Limit::None, (td::UINT2) std::ceil(TimelineCanvas::minHeight(n)), gui::Control::Limit::UseAsMin);
    }

    //call after the model changed elsewhere (properties, double click on a switch)
    void refresh()
    {
        if (_model)
            _edit.setText(_model->tripsText(), false);
        _canvas.refresh();
    }

    void onChanged(const std::function<void()>& fn) { _onChanged = fn; }
    void onError(const std::function<void(const td::String&)>& fn) { _onError = fn; }
    void onSwitchPicked(const std::function<void(const td::String&)>& fn) { _canvas.onSwitchPicked(fn); }
    void onViewTime(const std::function<void(double)>& fn) { _canvas.onViewTime(fn); }
};
