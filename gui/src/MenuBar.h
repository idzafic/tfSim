//
//  TFSimGUI - menu bar.
//
#pragma once
#include <gui/MenuBar.h>

class MenuBar : public gui::MenuBar
{
private:
    gui::SubMenu _subApp;
    gui::SubMenu _subFile;
    gui::SubMenu _subRun;
    gui::MenuItem* _pSolve = nullptr;
    gui::MenuItem* _pPF = nullptr;
protected:
    void populateSubAppMenu()
    {
        auto& items = _subApp.getItems();
        items[0].initAsQuitAppActionItem(tr("Quit"), "q");
    }

    void populateSubFileMenu()
    {
        auto& items = _subFile.getItems();
        items[0].initAsActionItem(tr("NewSim"), 50, "n");
        items[1].initAsActionItem(tr("Open"), 10, "o");
        items[2].initAsActionItem(tr("Save"), 20, "s");
        items[3].initAsActionItem(tr("SaveAs"), 40);
        items[4].initAsActionItem(tr("CloseTab"), 30, "w");
    }

    void populateSubRunMenu()
    {
        auto& items = _subRun.getItems();
        //power flow first, the simulation is the last stage (same order as the toolbar)
        items[0].initAsActionItem(tr("PowerFlow"), 20, "p");
        items[1].initAsActionItem(tr("Solve"), 10, "r");
        _pPF = &items[0];
        _pSolve = &items[1];
    }
public:
    MenuBar()
    : gui::MenuBar(3)
    , _subApp(10, "App", 1)
    , _subFile(20, tr("File"), 5)
    , _subRun(30, tr("Run"), 2)
    {
        populateSubAppMenu();
        populateSubFileMenu();
        populateSubRunMenu();
        _menus[0] = &_subApp;
        _menus[1] = &_subFile;
        _menus[2] = &_subRun;
    }

    void enableSolve(bool bEnable)
    {
        if (_pSolve)
            _pSolve->enable(bEnable);
        if (_pPF)
            _pPF->enable(bEnable);
    }
};
