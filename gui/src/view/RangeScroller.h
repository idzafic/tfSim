//
//  TFSimGUI - RangeScroller: a scroller for a visible window inside a longer range (for example the visible
//  part of a timeline inside the whole simulation time).
//
//  The track is the whole range [0, total]. The visible window [start, start + size] is a gray rectangle whose
//  length is proportional to size / total. The whole range is a gray outline without fill, the visible window
//  a filled gray rectangle; both span the full thickness of the control. Dragging the rectangle moves the window; a click beside it centres
//  the window there. Works horizontally and vertically.
//
//  Notification: every position change made by the user calls IRangeScrollConsumer::onRangeScroll directly
//  (a virtual call in the mouse handler, no message queue and no allocation), so the receiver can redraw at
//  the mouse rate. Positions set from code (setWindow) do not notify, which avoids feedback loops.
//  The scroller is a gui::Canvas, so it can be placed in any layout. It depends only on natGUI and could move
//  into the SDK as is; there a Consumer hook (for example onChangedValue(gui::RangeScroller*)) could replace
//  the interface.
//
#pragma once
#include <gui/Canvas.h>
#include <gui/Shape.h>
#include <gui/DrawableString.h>
#include <gui/_aux/CellInfo.h>
#include <string>
#include <algorithm>

class RangeScroller;

//receiver of the position changes made by the user
class IRangeScrollConsumer
{
public:
    //newStart: start of the visible window in range units; finished: false while dragging, true on release
    virtual void onRangeScroll(RangeScroller* pScroller, double newStart, bool finished) = 0;
};

class RangeScroller : public gui::Canvas
{
public:
    enum class Orientation : unsigned char {Horizontal = 0, Vertical};
    static constexpr double THICKNESS = 18;   //height (horizontal) or width (vertical)

protected:
    Orientation _orient;
    IRangeScrollConsumer* _pConsumer = nullptr;
    gui::Size _sz{600, 600};
    double _total = 1;        //whole range
    double _start = 0;        //visible window
    double _size = 1;
    double _marginA = 0;      //empty space before the track (left or top), for alignment with other views
    double _marginB = 0;      //empty space after the track (right or bottom)
    double _grab = -1;        //distance from the window start to the grab point, -1: not dragging
    std::string _label;       //drawn in the leading margin (horizontal only)

    bool horiz() const { return _orient == Orientation::Horizontal; }
    double along() const { return horiz() ? _sz.width : _sz.height; }    //length of the control
    double across() const { return horiz() ? _sz.height : _sz.width; }
    double trackLen() const
    {
        double v = along() - _marginA - _marginB;
        return v < 20 ? 20 : v;
    }
    double posOf(double v) const { return _marginA + v / _total * trackLen(); }
    double valOf(double p) const { return (p - _marginA) / trackLen() * _total; }
    double coord(const gui::Point& pt) const { return horiz() ? pt.x : pt.y; }

    //rectangle from positions a..b along the track and c..d across it
    gui::Rect rect(double a, double b, double c, double d) const
    {
        return horiz() ? gui::Rect(a, c, b, d) : gui::Rect(c, a, d, b);
    }

    double maxStart() const { return std::max(0.0, _total - _size); }

    void moveTo(double s, bool finished)
    {
        s = std::clamp(s, 0.0, maxStart());
        bool changed = (s != _start);
        _start = s;
        if (changed)
            reDraw();
        if (_pConsumer && (changed || finished))
            _pConsumer->onRangeScroll(this, _start, finished);
    }

    void onResize(const gui::Size& newSize) override
    {
        _sz = newSize;
        reDraw();
    }

    void onDraw(const gui::Rect&) override
    {
        getSize(_sz);
        gui::Shape::drawRect(gui::Rect(0, 0, _sz.width, _sz.height), td::ColorID::SysCtrlBack);
        //both rectangles use the full thickness of the control (height when horizontal, width when vertical)
        double c0 = 1, c1 = across() - 1;
        //visible window: filled gray (at least 6 px long, so it can always be grabbed)
        double a = posOf(_start);
        double b = posOf(_start + _size);
        if (b - a < 6)
            b = a + 6;
        gui::Shape::drawRect(rect(a, b, c0, c1), td::ColorID::Gray);
        //whole range: gray outline, no fill
        gui::Shape::drawRect(rect(_marginA, _marginA + trackLen(), c0, c1), td::ColorID::Gray, 1.0f);
        if (horiz() && !_label.empty() && _marginA > 20)
            gui::DrawableString::draw(td::String(_label), gui::Rect(4, 0, _marginA - 4, _sz.height), gui::Font::ID::SystemSmallest, td::ColorID::Gray, td::TextAlignment::Left);
    }

    //the thickness is fixed (height when horizontal, width when vertical); only the length follows the layout
    void measure(gui::CellInfo& cell) override
    {
        cell.clean();
        if (horiz())
        {
            cell.minHor = (td::UINT2) (THICKNESS * 4);
            cell.minVer = (td::UINT2) THICKNESS;
        }
        else
        {
            cell.minHor = (td::UINT2) THICKNESS;
            cell.minVer = (td::UINT2) (THICKNESS * 4);
        }
        adjustToPreferableSize(cell);
        cell.nResHor = horiz() ? 1 : 0;
        cell.nResVer = horiz() ? 0 : 1;
    }

    void reMeasure(gui::CellInfo& cell) override
    {
        measure(cell);
    }

    void onPrimaryButtonPressed(const gui::InputDevice& inputDevice) override
    {
        double v = valOf(coord(inputDevice.getModelPoint()));
        if (v >= _start && v <= _start + _size)
            _grab = v - _start;
        else
        {
            _grab = _size / 2;   //click beside the window: centre it there and keep dragging
            moveTo(v - _grab, false);
        }
    }

    void onCursorDragged(const gui::InputDevice& inputDevice) override
    {
        if (_grab < 0)
            return;
        moveTo(valOf(coord(inputDevice.getModelPoint())) - _grab, false);
    }

    void onPrimaryButtonReleased(const gui::InputDevice&) override
    {
        if (_grab < 0)
            return;
        _grab = -1;
        moveTo(_start, true);
    }

public:
    RangeScroller(Orientation orientation = Orientation::Horizontal)
    : gui::Canvas({gui::InputDevice::Event::PrimaryClicks, gui::InputDevice::Event::CursorDrag})
    , _orient(orientation)
    {
        enableResizeEvent(true);   //the thickness is fixed in measure()
    }

    Orientation getOrientation() const { return _orient; }
    void setConsumer(IRangeScrollConsumer* pConsumer) { _pConsumer = pConsumer; }

    //whole range and visible window, from code (no notification)
    void setWindow(double total, double start, double size)
    {
        _total = total > 0 ? total : 1;
        _size = std::clamp(size, 0.0, _total);
        _start = std::clamp(start, 0.0, maxStart());
        reDraw();
    }

    //empty space before and after the track, to line it up with a view next to it
    void setTrackMargins(double before, double after)
    {
        _marginA = before;
        _marginB = after;
        reDraw();
    }

    void setLabel(const std::string& label)
    {
        _label = label;
        reDraw();
    }

    double getWindowStart() const { return _start; }
    double getWindowSize() const { return _size; }
    double getTotal() const { return _total; }
    bool isDragging() const { return _grab >= 0; }
};
