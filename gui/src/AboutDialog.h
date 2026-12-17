//
//  TFSimGUI - About dialog: application and tfsim package version, required Python and the result of the
//  check of the interpreter in use (PythonEnv).
//
#pragma once
#include <gui/Dialog.h>
#include <gui/View.h>
#include <gui/Label.h>
#include <gui/GridLayout.h>
#include <gui/GridComposer.h>
#include <td/String.h>
#include "TFSimVersion.h"
#include "PythonEnv.h"
#include "AppSettings.h"

class AboutView : public gui::View
{
    gui::Label _lblTitle;
    gui::Label _lblSub;
    gui::Label _lblVer, _valVer;
    gui::Label _lblPkg, _valPkg;
    gui::Label _lblReq, _valReq;
    gui::Label _lblDeps, _valDeps;
    gui::Label _lblPy, _valPy;
    gui::Label _lblPyState, _valPyState;
    gui::Label _lblHome, _valHome;
    gui::Label _lblNatID;
    gui::GridLayout _gl;

    static td::String pkgText()
    {
        const td::String& src = AppSettings::get().tfsimSrc;
        td::String v = AppSettings::srcVersion(src);
        td::String t;
        bool bundled = !src.isEmpty() && src == AppSettings::bundledSrc();
        t.format("%s (%s: %s)", v.isEmpty() ? "?" : v.c_str(), bundled ? "installed with the app" : "folder", src.isEmpty() ? "-" : src.c_str());
        return t;
    }

public:
    AboutView(const PythonInfo& py)
    : _lblTitle(tr("appTitle"), gui::Font::ID::SystemLargestBold)
    , _lblSub(tr("aboutSub"))
    , _lblVer(tr("aboutVersion"))
    , _lblPkg(tr("aboutPkg"))
    , _lblReq(tr("aboutPyReq"))
    , _lblDeps(tr("aboutPyDeps"))
    , _lblPy(tr("aboutPy"))
    , _lblPyState(tr("aboutPyState"))
    , _lblHome(tr("aboutHome"))
    , _lblNatID(tr("aboutNatID"))
    , _gl(10, 2)
    {
        td::String s;
        s.format("%s (%s)", TFSIM_VERSION, TFSIM_BUILD_DATE);
        _valVer.setTitle(s);
        _valPkg.setTitle(pkgText());
        s.format("Python %s", TFSIM_PY_REQUIRES);
        _valReq.setTitle(s);
        _valDeps.setTitle(td::String(TFSIM_PY_DEPS));
        _valPy.setTitle(AppSettings::get().python);
        if (!py.checked)
            _valPyState.setTitle(tr("aboutPyNotChecked"));
        else if (py.ok())
        {
            s.format("OK: %s", py.summary().c_str());
            _valPyState.setTitle(s);
        }
        else
        {
            s.format("%s: %s", tr("aboutPyProblem").c_str(), py.summary().c_str());
            _valPyState.setTitle(s);
        }
        _valHome.setTitle(td::String("https://github.com/idzafic/tfSim"));

        gui::GridComposer gc(_gl);
        gc.appendRow(_lblTitle, 2);
        gc.appendRow(_lblSub, 2);
        gc.appendRow(_lblVer, td::HAlignment::Right) << _valVer;
        gc.appendRow(_lblPkg, td::HAlignment::Right) << _valPkg;
        gc.appendRow(_lblReq, td::HAlignment::Right) << _valReq;
        gc.appendRow(_lblDeps, td::HAlignment::Right) << _valDeps;
        gc.appendRow(_lblPy, td::HAlignment::Right) << _valPy;
        gc.appendRow(_lblPyState, td::HAlignment::Right) << _valPyState;
        gc.appendRow(_lblHome, td::HAlignment::Right) << _valHome;
        gc.appendRow(_lblNatID, 2);
        setLayout(&_gl);
    }
};

class AboutDialog : public gui::Dialog
{
    AboutView _view;
public:
    AboutDialog(gui::Frame* pFrame, const PythonInfo& py, td::UINT4 wndID = 0)
    : gui::Dialog(pFrame, {{gui::Dialog::Button::ID::OK, tr("aboutOK"), gui::Button::Type::Default}}, gui::Size(640, 300), wndID)
    , _view(py)
    {
        setTitle(tr("aboutTitle"));
        setCentralView(&_view);
    }
};
