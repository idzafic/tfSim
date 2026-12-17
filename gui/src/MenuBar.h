//
//  TFSimGUI - menu bar.
//
#pragma once
#include <gui/MenuBar.h>
#include <vector>
#include "AppSettings.h"

class MenuBar : public gui::MenuBar
{
private:
    gui::SubMenu _subApp;
    gui::SubMenu _subFile;
    gui::SubMenu _subRun;
    gui::MenuItem* _pSolve = nullptr;
    gui::MenuItem* _pPF = nullptr;
    std::vector<ExampleFile> _examples;
protected:
    void populateSubAppMenu()
    {
        auto& items = _subApp.getItems();
        items[0].initAsActionItem(tr("About"), 10);
        items[1].initAsQuitAppActionItem(tr("Quit"), "q");
    }

    void populateSubFileMenu()
    {
        auto& items = _subFile.getItems();
        items[0].initAsActionItem(tr("NewSim"), 50, "n");
        items[1].initAsActionItem(tr("Open"), 10, "o");
        items[2].initAsActionItem(tr("Save"), 20, "s");
        items[3].initAsActionItem(tr("SaveAs"), 40);
        items[4].initAsActionItem(tr("CloseTab"), 30, "w");
        //File > Examples: networks and demos installed with the app (opened read only, results go to Documents/tfSim)
        items[5].initAsSubMenu(1, tr("Examples"), _examples.empty() ? 1 : _examples.size());
        auto& sub = items[5].getItems();
        if (_examples.empty())
        {
            sub[0].initAsActionItem(tr("noExamples"), 100);
            sub[0].enable(false);
        }
        for (size_t i = 0; i < _examples.size(); ++i)
            sub[i].initAsActionItem(_examples[i].label, (unsigned char) (100 + i));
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
    , _examples(limited(AppSettings::examples()))
    , _subApp(10, "App", 2)
    , _subFile(20, tr("File"), 6)
    , _subRun(30, tr("Run"), 2)
    {
        populateSubAppMenu();
        populateSubFileMenu();
        populateSubRunMenu();
        _menus[0] = &_subApp;
        _menus[1] = &_subFile;
        _menus[2] = &_subRun;
    }

    static std::vector<ExampleFile> limited(std::vector<ExampleFile> v)
    {
        if (v.size() > 150)
            v.resize(150);   //action ids 100..249
        return v;
    }

    //file of File > Examples item actionID (empty if none)
    td::String exampleFile(td::BYTE actionID) const
    {
        if (actionID < 100 || (size_t) (actionID - 100) >= _examples.size())
            return td::String();
        return _examples[actionID - 100].path;
    }

    void enableSolve(bool bEnable)
    {
        if (_pSolve)
            _pSolve->enable(bEnable);
        if (_pPF)
            _pPF->enable(bEnable);
    }
};
