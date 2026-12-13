//
//  TFSimGUI - shown when no tab is open.
//
#pragma once
#include <gui/View.h>
#include <gui/Label.h>
#include <gui/VerticalLayout.h>

class BackView : public gui::View
{
    gui::Label _lbl;
    gui::VerticalLayout _vl;
public:
    BackView()
    : _lbl(gui::tr("emptyInfo"))
    , _vl(3)
    {
        _vl.appendSpacer();
        _vl.append(_lbl, td::HAlignment::Center);
        _vl.appendSpacer();
        setLayout(&_vl);
    }
};
