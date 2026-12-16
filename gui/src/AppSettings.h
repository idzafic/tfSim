//
//  TFSimGUI - application wide settings (Python interpreter and the tfsim source folder).
//
#pragma once
#include <mu/IAppProperties.h>
#include <td/String.h>
#include <filesystem>
#include "model/NetworkModel.h"

#ifndef TFSIM_SRC_DIR
#define TFSIM_SRC_DIR ""
#endif

class AppSettings
{
    mu::IAppProperties* _props = nullptr;
public:
    td::String python;
    td::String tfsimSrc;

    static AppSettings& get()
    {
        static AppSettings s;
        return s;
    }

    static td::String defaultPython()
    {
        namespace fs = std::filesystem;
#ifdef MU_WINDOWS
        return td::String("python");
#else
        const char* cand[] = {
            "/Library/Frameworks/Python.framework/Versions/3.13/bin/python3.13",
            "/Library/Frameworks/Python.framework/Versions/3.12/bin/python3.12",
            "/opt/homebrew/bin/python3",
            "/usr/local/bin/python3",
            "/usr/bin/python3"};
        for (const char* c : cand)
        {
            std::error_code ec;
            if (fs::exists(c, ec))
                return td::String(c);
        }
        return td::String("python3");
#endif
    }

    static td::String defaultSrc()
    {
        namespace fs = std::filesystem;
        std::error_code ec;
        fs::path p(TFSIM_SRC_DIR);
        if (!p.empty() && fs::exists(p / "tfsim" / "api.py", ec))
            return td::String(fs::weakly_canonical(p, ec));
        return td::String();
    }

    void load(mu::IAppProperties* props)
    {
        _props = props;
        python = defaultPython();
        tfsimSrc = defaultSrc();
        if (_props)
        {
            python = _props->getValue("tfsim/python", python.c_str());
            tfsimSrc = _props->getValue("tfsim/src", tfsimSrc.c_str());
        }
        if (python.isEmpty())
            python = defaultPython();
    }

    void save()
    {
        if (!_props)
            return;
        _props->setValue("tfsim/python", python.c_str());
        _props->setValue("tfsim/src", tfsimSrc.c_str());
    }

    static td::String outDir(const NetworkModel& model)
    {
        td::String d;
        d.format("%s/tfsim_out/%s", model.getFolder().c_str(), model.getName().c_str());
        return d;
    }
};
