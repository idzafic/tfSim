//
//  TFSimGUI - tab view: network configurations and plots.
//
#pragma once
#include <gui/TabView.h>
#include "BackView.h"

class DynTabView : public gui::TabView
{
private:
    BackView _backgroundView;
public:
    DynTabView()
    : gui::TabView(gui::TabHeader::Type::FitToText, 8, 64)
    {
        setBackgroundView(&_backgroundView);
    }
};
