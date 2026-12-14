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
#include <string>
#include "MenuBar.h"
#include "ToolBar.h"
#include "DynTabView.h"
#include "AppSettings.h"
#include "view/ConfigView.h"
#include "plot/TerminalPlotView.h"
#include "solve/PyRunner.h"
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

    void setText(const std::string& s)
    {
        _lbl.setTitle(td::String(s));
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
    std::string _solvingFile;

    ConfigView* configAt(int pos)
    {
        if (pos < 0)
            return nullptr;
        return dynamic_cast<ConfigView*>(_tabs.getView(pos));
    }

    ConfigView* findConfig(const std::string& fileName, int* pPos = nullptr)
    {
        if (fileName.empty())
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

    static std::string tagOf(const NetworkModel& m)
    {
        std::string tag = m.getName();
        for (char& c : tag)
            if (c == ' ' || c == '"' || c == '\'')
                c = '_';
        return tag;
    }

    //power flow of an earlier run, if it is newer than the network file
    void loadLastPowerFlow(ConfigView* cv)
    {
        NetworkModel& m = cv->getModel();
        std::string fn = PyRunner::pfFile(AppSettings::outDir(m), tagOf(m));
        std::error_code ec;
        auto tPf = std::filesystem::last_write_time(fn, ec);
        if (ec)
            return;
        auto tXml = std::filesystem::last_write_time(m.getFileName(), ec);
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
    MainWindow(const std::vector<std::string>& filesToOpen)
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
    }

    bool openFile(const std::string& fileName)
    {
        int pos = -1;
        if (findConfig(fileName, &pos))
        {
            _tabs.showView(pos);
            return true;
        }
        ConfigView* cv = new ConfigView;
        std::string err;
        if (!cv->load(fileName, err))
        {
            delete cv;
            showAlert(tr("openFailed"), td::String(err));
            return false;
        }
        cv->onModified([this, cv]() { markModified(cv); });
        loadLastPowerFlow(cv);
        _tabs.addView(cv, td::String(cv->getModel().getName()), &_symbConfig);
        _statusBar.setText(fileName);
        return true;
    }

    //"New simulation": default network (G1, G2, L1, L2 connected, other switches open), untitled until saved
    void newSimulation()
    {
        ConfigView* cv = new ConfigView;
        std::string err;
        std::string name = std::string(tr("newSimName").c_str()) + " " + std::to_string(++_nNew);
        if (!cv->loadNew(g_defaultNetworkXml, name, err))
        {
            delete cv;
            showAlert(tr("openFailed"), td::String(err));
            return;
        }
        cv->onModified([this, cv]() { markModified(cv); });
        int pos = _tabs.addView(cv, td::String(name), &_symbConfig);
        _tabs.setModified(pos, true);
        _statusBar.setText(name);
    }

    //asks for a file name, saves and calls fnAfter on success
    void saveAs(ConfigView* cv, std::function<void()> fnAfter = nullptr)
    {
        std::string defName = cv->getModel().getName() + ".xml";
        gui::SaveFileDialog::show(this, tr("saveAsF"), "*.xml", 40, [this, cv, fnAfter](gui::FileDialog* pDlg)
        {
            if (pDlg->getStatus() != gui::FileDialog::Status::OK)
                return;
            std::string fn(pDlg->getFileName().c_str());
            if (fn.size() < 4 || fn.compare(fn.size() - 4, 4, ".xml") != 0)
                fn += ".xml";
            int pos = _tabs.getViewPos(cv);
            if (pos < 0)
                return; //tab closed meanwhile
            if (!cv->getModel().save(fn))
            {
                showAlert(tr("saveFailed"), td::String(fn));
                return;
            }
            _tabs.setTitle(pos, td::String(cv->getModel().getName()));
            markModified(cv);
            _statusBar.setText(std::string(tr("saved").c_str()) + " " + fn);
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
            showAlert(tr("saveFailed"), td::String(cv->getModel().getFileName()));
            return;
        }
        markModified(cv);
        _statusBar.setText(std::string(tr("saved").c_str()) + " " + cv->getModel().getFileName());
    }

    void enableSolve(bool bEnable)
    {
        _toolBar.enableSolve(bEnable);
        _mainMenuBar.enableSolve(bEnable);
    }

    void showPlots(const std::string& configFile, const std::string& name, const SolveResult& res)
    {
        const char* terms[] = {"LEFT", "RIGHT"};
        const std::string* cfgs[] = {&res.cfgLeft, &res.cfgRight};
        int firstPos = -1;
        for (int k = 0; k < 2; ++k)
        {
            if (cfgs[k]->empty())
                continue;
            Comtrade ct;
            if (!ct.load(*cfgs[k]))
            {
                showAlert(tr("comtradeFailed"), td::String(ct.error));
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
                    if (p && p->getConfigFile() == configFile && p->getTerminal() == terms[k] && p->isVoltage() == voltage)
                    {
                        pv = p;
                        pos = i;
                        break;
                    }
                }
                if (!pv)
                {
                    pv = new TerminalPlotView(configFile, terms[k], voltage);
                    std::string title = name + " " + terms[k] + (voltage ? " u" : " i");
                    pos = _tabs.addView(pv, td::String(title), &_imgPlot);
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
            std::string msg;
            for (const auto& sw : bad)
                msg += m.notInServiceMessage(sw) + "\n";
            msg += "Remove these toggles or put the elements in service.";
            showAlert(tr("notInService"), td::String(msg));
            return;
        }
        auto late = m.togglesAfterEnd();
        if (!late.empty() && !pfOnly)
        {
            std::string msg;
            for (const auto& t : late)
                msg += m.afterEndMessage(t) + "\n";
            showAlert(tr("afterEnd"), td::String(msg));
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
            showAlert(tr("saveFailed"), td::String(m.getFileName()));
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
        _statusBar.setText(std::string(tr("solving").c_str()) + " " + job.tag + " ...");
        std::string name = m.getName();
        _statusBar.setProgress(0);
        auto onProgress = [this, name](const SolveProgress& p)
        {
            _statusBar.setProgress(p.fraction);
            char buf[160];
            const char* what = p.phase == "pf" ? "power flow" : p.phase == "init" ? "initialisation" :
                               p.phase == "write" ? "writing COMTRADE" : p.phase == "done" ? "done" : "simulation";
            if (p.phase == "sim" && p.durationMs > 0)
                snprintf(buf, sizeof(buf), "%s %s: %s %.1f / %.0f ms (%.0f %%)", tr("solving").c_str(), name.c_str(), what, p.tMs, p.durationMs, p.fraction * 100);
            else
                snprintf(buf, sizeof(buf), "%s %s: %s (%.0f %%)", tr("solving").c_str(), name.c_str(), what, p.fraction * 100);
            _statusBar.setText(buf);
        };
        PyRunner::runAsync(job, [this, job, name](const SolveResult& res)
        {
            _solving = false;
            enableSolve(true);
            _statusBar.setProgress(res.exitCode == 0 ? 1.0 : 0.0);
            //power flow on the network (the tab may have been closed meanwhile)
            if (!res.pfJson.empty())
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
                _statusBar.setText(std::string(tr("solveFailed").c_str()) + " " + name);
                std::string out = res.output;
                if (out.size() > 2500)
                    out = "..." + out.substr(out.size() - 2500);
                showAlert(tr("solveFailed"), td::String(out));
                return;
            }
            char buf[160];
            snprintf(buf, sizeof(buf), "%s %s (%.1f s): %s", tr("solved").c_str(), name.c_str(), res.seconds, job.outDir.c_str());
            _statusBar.setText(buf);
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
        if (menuID == 20)
        {
            switch (actionID)
            {
                case 10:
                {
                    gui::OpenFileDialog::show(this, tr("openF"), {{tr("tfsimXML"), "*.xml"}}, actionID, [this](gui::FileDialog* pFileDlg)
                    {
                        if (pFileDlg->getStatus() == gui::FileDialog::Status::OK)
                            openFile(std::string(pFileDlg->getFileName().c_str()));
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
