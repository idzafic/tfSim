//
//  TFSimGUI - main window: tabs with network configurations and terminal plots, Open/Save/Solve.
//
#pragma once
#include <gui/Window.h>
#include <gui/FileDialog.h>
#include <gui/StatusBar.h>
#include <gui/Label.h>
#include <gui/ProgressIndicator.h>
#include <gui/Symbol.h>
#include <gui/Image.h>
#include <vector>
#include <td/String.h>
#include <td/MutableString.h>
#include "MenuBar.h"
#include "ToolBar.h"
#include "DynTabView.h"
#include "AppSettings.h"
#include "view/ConfigView.h"
#include "plot/TerminalPlotView.h"
#include "solve/PyRunner.h"
#include "PythonEnv.h"
#include "AboutDialog.h"
#include <gui/Alert.h>
#include <thread>
#include "DefaultNetwork.h"

class StatusBar : public gui::StatusBar
{
    gui::Label _lbl;
    gui::ProgressIndicator _progress;
public:
    StatusBar()
    : gui::StatusBar(2)
    , _lbl(gui::tr("ready"))
    , _progress(gui::tr("solveProgressTT"))
    {
        _layout << _lbl << _progress;
        setLayout(&_layout);
        _progress.setValue(0.0);
    }

    void setProgress(double f)
    {
        _progress.setValue(f < 0 ? 0.0 : (f > 1 ? 1.0 : f));
    }

    void setText(const td::String& s)
    {
        _lbl.setTitle(s);
    }

    //"<prefix> <s>"
    void setText(const td::String& prefix, const td::String& s)
    {
        td::String t;
        t.format("%s %s", prefix.c_str(), s.c_str());
        _lbl.setTitle(t);
    }
};

class MainWindow : public gui::Window
{
protected:
    MenuBar _mainMenuBar;
    ToolBar _toolBar;
    StatusBar _statusBar;
    DynTabView _tabs;
    gui::Symbol _symbConfig;
    gui::Image _imgPlot;
    int _nNew = 0;
    bool _solving = false;
    td::String _solvingFile;
    PythonInfo _py;           //result of the last check of the Python interpreter
    bool _pyChecking = false;

    ConfigView* configAt(int pos)
    {
        if (pos < 0)
            return nullptr;
        return dynamic_cast<ConfigView*>(_tabs.getView(pos));
    }

    ConfigView* findConfig(const td::String& fileName, int* pPos = nullptr)
    {
        if (fileName.isEmpty())
            return nullptr;
        int n = _tabs.getNumberOfViews();
        for (int i = 0; i < n; ++i)
        {
            ConfigView* cv = configAt(i);
            if (cv && cv->getModel().getFileName() == fileName)
            {
                if (pPos) *pPos = i;
                return cv;
            }
        }
        return nullptr;
    }

    //configuration of the current tab (a plot tab points to its configuration)
    ConfigView* currentConfig()
    {
        int pos = _tabs.getCurrentViewPos();
        if (pos < 0)
            return nullptr;
        if (ConfigView* cv = configAt(pos))
            return cv;
        if (auto pv = dynamic_cast<TerminalPlotView*>(_tabs.getView(pos)))
            return findConfig(pv->getConfigFile());
        return nullptr;
    }

    static td::String tagOf(const NetworkModel& m)
    {
        td::String name = m.getName();
        td::MutableString tag;
        tag.reserve(name.length() + 1);
        for (const char* c = name.c_str(); *c; ++c)
            tag.append((*c == ' ' || *c == '"' || *c == '\'') ? '_' : *c);
        return tag.getString().clone();
    }

    //power flow of an earlier run, if it is newer than the network file
    void loadLastPowerFlow(ConfigView* cv)
    {
        NetworkModel& m = cv->getModel();
        td::String fn = PyRunner::pfFile(AppSettings::outDir(m), tagOf(m));
        std::error_code ec;
        auto tPf = std::filesystem::last_write_time(std::filesystem::path(fn.c_str()), ec);
        if (ec)
            return;
        auto tXml = std::filesystem::last_write_time(std::filesystem::path(m.getFileName().c_str()), ec);
        PowerFlow pf;
        if (!pf.load(fn))
            return;
        pf.stale = (!ec && tXml > tPf);
        cv->setPowerFlow(pf);
    }

    void markModified(ConfigView* cv)
    {
        int pos = _tabs.getViewPos(cv);
        if (pos >= 0)
            _tabs.setModified(pos, cv->getModel().isModified());
    }

public:
    MainWindow(const std::vector<td::String>& filesToOpen)
    : gui::Window(gui::Size(1500, 900))
    , _symbConfig(":gen")
    , _imgPlot(":imgPlot")
    {
        setTitle(tr("appTitle"));
        _mainMenuBar.setAsMain(this);
        _toolBar.forwardMessagesTo(this);
        setToolBar(_toolBar);
        setCentralView(&_tabs, gui::Frame::FixSizes::No);
        setStatusBar(_statusBar);
        for (const auto& f : filesToOpen)
            openFile(f);
        gui::thread::asyncExecInMainThread([this]() { checkPython(true); });
    }

    //checks the configured interpreter in a worker thread; at startup a missing or too old Python is replaced
    //by a suitable one that is found on this computer, otherwise the user gets a report what to install
    void checkPython(bool atStartup, std::function<void()> fnAfter = nullptr)
    {
        if (_pyChecking)
            return;
        _pyChecking = true;
        //no status bar text here: a new label text re-lays out the window, and a window without tabs
        //shrinks to the size of its toolbar (macOS); the result is in the About dialog
        td::String python = AppSettings::get().python;
        td::String src = AppSettings::get().tfsimSrc;
        std::thread([this, python, src, atStartup, fnAfter]()
        {
            PythonInfo info = PythonEnv::check(python, src);
            PythonInfo alt;
            if (!info.ok() && atStartup)
                alt = PythonEnv::findSuitable(python, src);
            gui::thread::asyncExecInMainThread([this, info, alt, fnAfter]()
            {
                _pyChecking = false;
                if (!info.ok() && alt.ok())
                {
                    //a suitable interpreter exists: use it from now on
                    AppSettings::get().python = alt.exe;
                    AppSettings::get().save();
                    _py = alt;
                }
                else
                {
                    _py = info;
                    if (!info.ok())
                        showAlert(tr("pyProblemTitle"), info.problem());
                }
                if (fnAfter)
                    fnAfter();
            });
        }).detach();
    }

    void showAbout()
    {
        const td::UINT4 aboutID = 7301;
        if (auto pDlg = getAttachedWindow(aboutID))
        {
            pDlg->setFocus();
            return;
        }
        //the dialog shows the interpreter as it is now (it may have been changed in the settings)
        auto fnOpen = [this, aboutID]()
        {
            AboutDialog* pDlg = new AboutDialog(this, _py, aboutID);
            pDlg->keepOnTopOfParent();
            pDlg->open();
        };
        if (_py.checked && _py.exe == AppSettings::get().python)
            fnOpen();
        else
            checkPython(false, fnOpen);
    }

    bool openFile(const td::String& fileName)
    {
        int pos = -1;
        if (findConfig(fileName, &pos))
        {
            _tabs.showView(pos);
            return true;
        }
        ConfigView* cv = new ConfigView;
        td::String err;
        if (!cv->load(fileName, err))
        {
            delete cv;
            showAlert(tr("openFailed"), err);
            return false;
        }
        cv->onModified([this, cv]() { markModified(cv); });
        loadLastPowerFlow(cv);
        _tabs.addView(cv, cv->getModel().getName(), &_symbConfig);
        _statusBar.setText(fileName);
        return true;
    }

    //"New simulation": default network (G1, G2, L1, L2 connected, other switches open), untitled until saved
    void newSimulation()
    {
        ConfigView* cv = new ConfigView;
        td::String err;
        td::String name;
        name.format("%s %d", tr("newSimName").c_str(), ++_nNew);
        if (!cv->loadNew(g_defaultNetworkXml, name, err))
        {
            delete cv;
            showAlert(tr("openFailed"), err);
            return;
        }
        cv->onModified([this, cv]() { markModified(cv); });
        int pos = _tabs.addView(cv, name, &_symbConfig);
        _tabs.setModified(pos, true);
        _statusBar.setText(name);
    }

    //asks for a file name, saves and calls fnAfter on success
    void saveAs(ConfigView* cv, std::function<void()> fnAfter = nullptr)
    {
        td::String defName;
        defName.format("%s.xml", cv->getModel().getName().c_str());
        gui::SaveFileDialog::show(this, tr("saveAsF"), "*.xml", 40, [this, cv, fnAfter](gui::FileDialog* pDlg)
        {
            if (pDlg->getStatus() != gui::FileDialog::Status::OK)
                return;
            td::String fn = pDlg->getFileName();
            if (!fn.endsWith(".xml"))
                fn.format("%s.xml", pDlg->getFileName().c_str());
            int pos = _tabs.getViewPos(cv);
            if (pos < 0)
                return; //tab closed meanwhile
            if (!cv->getModel().save(fn))
            {
                showAlert(tr("saveFailed"), fn);
                return;
            }
            _tabs.setTitle(pos, cv->getModel().getName());
            markModified(cv);
            _statusBar.setText(tr("saved"), fn);
            if (fnAfter)
                fnAfter();
        }, "", defName.c_str());
    }

    void saveCurrent(bool bAs = false)
    {
        ConfigView* cv = currentConfig();
        if (!cv)
            return;
        if (bAs || cv->getModel().isUntitled())
        {
            saveAs(cv);
            return;
        }
        if (!cv->getModel().save())
        {
            showAlert(tr("saveFailed"), cv->getModel().getFileName());
            return;
        }
        markModified(cv);
        _statusBar.setText(tr("saved"), cv->getModel().getFileName());
    }

    void enableSolve(bool bEnable)
    {
        _toolBar.enableSolve(bEnable);
        _mainMenuBar.enableSolve(bEnable);
    }

    void showPlots(const td::String& configFile, const td::String& name, const SolveResult& res)
    {
        const char* terms[] = {"LEFT", "RIGHT"};
        const td::String* cfgs[] = {&res.cfgLeft, &res.cfgRight};
        int firstPos = -1;
        for (int k = 0; k < 2; ++k)
        {
            if (cfgs[k]->isEmpty())
                continue;
            Comtrade ct;
            if (!ct.load(*cfgs[k]))
            {
                showAlert(tr("comtradeFailed"), ct.error);
                continue;
            }
            //one tab for the voltages and one for the currents of this terminal; reuse existing tabs
            for (int q = 0; q < 2; ++q)
            {
                bool voltage = (q == 0);
                TerminalPlotView* pv = nullptr;
                int n = _tabs.getNumberOfViews();
                int pos = -1;
                for (int i = 0; i < n; ++i)
                {
                    auto p = dynamic_cast<TerminalPlotView*>(_tabs.getView(i));
                    if (p && p->getConfigFile() == configFile && p->getTerminal().cCompare(terms[k]) == 0 && p->isVoltage() == voltage)
                    {
                        pv = p;
                        pos = i;
                        break;
                    }
                }
                if (!pv)
                {
                    pv = new TerminalPlotView(configFile, td::String(terms[k]), voltage);
                    td::String title;
                    title.format("%s %s %s", name.c_str(), terms[k], voltage ? "u" : "i");
                    pos = _tabs.addView(pv, title, &_imgPlot);
                }
                pv->setData(ct);
                if (firstPos < 0)
                    firstPos = pos;
            }
        }
        if (firstPos >= 0)
            _tabs.showView(firstPos);
    }

    //pfOnly: power flow only (fast), the result is shown on the network; otherwise simulation and plots
    void solve(bool pfOnly = false)
    {
        if (_solving)
            return;
        ConfigView* cv = currentConfig();
        if (!cv)
        {
            showAlert(tr("noConfig"), tr("noConfigInfo"));
            return;
        }
        NetworkModel& m = cv->getModel();
        //toggles on switches of elements that are not in service (for example S8 with the arc branch off)
        auto bad = m.unusableToggledSwitches();
        if (!bad.empty())
        {
            td::MutableString msg;
            msg.reserve(256);
            for (const auto& sw : bad)
            {
                msg += m.notInServiceMessage(sw);
                msg += "\n";
            }
            msg += "Remove these toggles or put the elements in service.";
            showAlert(tr("notInService"), msg.getString().clone());
            return;
        }
        auto late = m.togglesAfterEnd();
        if (!late.empty() && !pfOnly)
        {
            td::MutableString msg;
            msg.reserve(256);
            for (const auto& t : late)
            {
                msg += m.afterEndMessage(t);
                msg += "\n";
            }
            showAlert(tr("afterEnd"), msg.getString().clone());
            return;
        }
        if (m.isUntitled())
        {
            //a new network needs a file first; solve right after it is saved
            saveAs(cv, [this, cv, pfOnly]() { int pos = _tabs.getViewPos(cv); if (pos >= 0) { _tabs.showView(pos); solve(pfOnly); } });
            return;
        }
        if (!m.save())
        {
            showAlert(tr("saveFailed"), m.getFileName());
            return;
        }
        markModified(cv);
        SolveJob job;
        job.python = AppSettings::get().python;
        job.tfsimSrc = AppSettings::get().tfsimSrc;
        job.xmlFile = m.getFileName();
        job.outDir = AppSettings::outDir(m);
        job.tag = tagOf(m);
        job.pfOnly = pfOnly;
        _solving = true;
        _solvingFile = job.xmlFile;
        enableSolve(false);
        {
            td::String t;
            t.format("%s %s ...", tr("solving").c_str(), job.tag.c_str());
            _statusBar.setText(t);
        }
        td::String name = m.getName();
        _statusBar.setProgress(0);
        auto onProgress = [this, name](const SolveProgress& p)
        {
            _statusBar.setProgress(p.fraction);
            const char* what = p.phase.compareConstStr("pf") ? "power flow" : p.phase.compareConstStr("init") ? "initialisation" :
                               p.phase.compareConstStr("write") ? "writing COMTRADE" : p.phase.compareConstStr("done") ? "done" : "simulation";
            td::String t;
            if (p.phase.compareConstStr("sim") && p.durationMs > 0)
                t.format("%s %s: %s %.1f / %.0f ms (%.0f %%)", tr("solving").c_str(), name.c_str(), what, p.tMs, p.durationMs, p.fraction * 100);
            else
                t.format("%s %s: %s (%.0f %%)", tr("solving").c_str(), name.c_str(), what, p.fraction * 100);
            _statusBar.setText(t);
        };
        PyRunner::runAsync(job, [this, job, name](const SolveResult& res)
        {
            _solving = false;
            enableSolve(true);
            _statusBar.setProgress(res.exitCode == 0 ? 1.0 : 0.0);
            //power flow on the network (the tab may have been closed meanwhile)
            if (!res.pfJson.isEmpty())
            {
                if (ConfigView* c = findConfig(job.xmlFile))
                {
                    PowerFlow pf;
                    if (pf.load(res.pfJson))
                        c->setPowerFlow(pf);
                }
            }
            if (res.exitCode != 0)
            {
                _statusBar.setText(tr("solveFailed"), name);
                td::String out = res.output;
                size_t len = out.length();
                if (len > 2500)
                {
                    //last 2500 bytes, from the start of a UTF-8 character
                    const char* b = out.c_str() + len - 2500;
                    while (((unsigned char) *b & 0xC0) == 0x80)
                        ++b;
                    td::MutableString tail;
                    tail.reserve(2600);
                    tail += "...";
                    tail += b;
                    out = tail.getString().clone();
                }
                showAlert(tr("solveFailed"), out);
                return;
            }
            td::String t;
            t.format("%s %s (%.1f s): %s", tr("solved").c_str(), name.c_str(), res.seconds, job.outDir.c_str());
            _statusBar.setText(t);
            if (!job.pfOnly)
                showPlots(job.xmlFile, name, res);
        }, onProgress);
    }

protected:
    bool shouldClose() override
    {
        return true;
    }

    bool onActionItem(gui::ActionItemDescriptor& aiDesc) override
    {
        auto [menuID, firstSubMenuID, lastSubMenuID, actionID] = aiDesc.getIDs();
        if (menuID == 10 && actionID == 10)
        {
            showAbout();
            return true;
        }
        if (menuID == 20 && firstSubMenuID == 1)
        {
            td::String fn = _mainMenuBar.exampleFile(actionID);
            if (!fn.isEmpty())
                openFile(fn);
            return true;
        }
        if (menuID == 20)
        {
            switch (actionID)
            {
                case 10:
                {
                    gui::OpenFileDialog::show(this, tr("openF"), {{tr("tfsimXML"), "*.xml"}}, actionID, [this](gui::FileDialog* pFileDlg)
                    {
                        if (pFileDlg->getStatus() == gui::FileDialog::Status::OK)
                            openFile(pFileDlg->getFileName());
                    });
                    return true;
                }
                case 20:
                    saveCurrent();
                    return true;
                case 40:
                    saveCurrent(true);
                    return true;
                case 50:
                    newSimulation();
                    return true;
                case 30:
                {
                    int pos = _tabs.getCurrentViewPos();
                    if (pos >= 0)
                        _tabs.removeView(pos);
                    return true;
                }
                default:
                    return false;
            }
        }
        if (menuID == 30 && (actionID == 10 || actionID == 20))
        {
            solve(actionID == 20);
            return true;
        }
        return false;
    }
};
