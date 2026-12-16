//
//  TFSimGUI - main toolbar: New, Open, Save, Power flow, Solve.
//  Vector symbols (res/symbols/toolbar) drawn in the system text colour.
//
#pragma once
#include <gui/ToolBar.h>
#include <gui/Symbol.h>

class ToolBar : public gui::ToolBar
{
protected:
    gui::Symbol _symNew;
    gui::Symbol _symOpen;
    gui::Symbol _symSave;
    gui::Symbol _symSolve;
    gui::Symbol _symPF;
    gui::ToolBarItem* _pSolve = nullptr;
    gui::ToolBarItem* _pPF = nullptr;
public:
    ToolBar()
    : gui::ToolBar("mainToolBar", 6)
    , _symNew(":tbNew")
    , _symOpen(":tbOpen")
    , _symSave(":tbSave")
    , _symSolve(":tbSolve")
    , _symPF(":tbPowerFlow")
    {
        addItem(tr("NewSim"), &_symNew, tr("NewSimTT"), 20, 0, 0, 50);
        addItem(tr("Open"), &_symOpen, tr("openTT"), 20, 0, 0, 10);
        addItem(tr("Save"), &_symSave, tr("SaveTT"), 20, 0, 0, 20);
        addSpaceItem();
        //power flow first: the simulation (time domain solve) is the last stage
        auto pos = addItem(tr("PowerFlow"), &_symPF, tr("PowerFlowTT"), 30, 0, 0, 20);
        _pPF = getItem(pos);
        pos = addItem(tr("Solve"), &_symSolve, tr("SolveTT"), 30, 0, 0, 10);
        _pSolve = getItem(pos);
    }

    void enableSolve(bool bEnable)
    {
        if (_pSolve)
            _pSolve->enable(bEnable);
        if (_pPF)
            _pPF->enable(bEnable);
    }
};
