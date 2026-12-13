//
//  TFSimGUI - application wide settings (Python interpreter and the tfsim source folder).
//
#pragma once
#include <mu/IAppProperties.h>
#include <string>
#include <filesystem>
#include "model/NetworkModel.h"

#ifndef TFSIM_SRC_DIR
#define TFSIM_SRC_DIR ""
#endif

class AppSettings
{
    mu::IAppProperties* _props = nullptr;
public:
    std::string python;
    std::string tfsimSrc;

    static AppSettings& get()
    {
        static AppSettings s;
        return s;
    }

    static std::string defaultPython()
    {
        namespace fs = std::filesystem;
#ifdef MU_WINDOWS
        return "python";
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
                return c;
        }
        return "python3";
#endif
    }

    static std::string defaultSrc()
    {
        namespace fs = std::filesystem;
        std::error_code ec;
        fs::path p(TFSIM_SRC_DIR);
        if (!p.empty() && fs::exists(p / "tfsim" / "api.py", ec))
            return fs::weakly_canonical(p, ec).string();
        return "";
    }

    void load(mu::IAppProperties* props)
    {
        _props = props;
        python = defaultPython();
        tfsimSrc = defaultSrc();
        if (_props)
        {
            td::String py = _props->getValue("tfsim/python", python.c_str());
            td::String src = _props->getValue("tfsim/src", tfsimSrc.c_str());
            python = py.c_str();
            tfsimSrc = src.c_str();
        }
        if (python.empty())
            python = defaultPython();
    }

    void save()
    {
        if (!_props)
            return;
        _props->setValue("tfsim/python", python.c_str());
        _props->setValue("tfsim/src", tfsimSrc.c_str());
    }

    static std::string outDir(const NetworkModel& model)
    {
        return model.getFolder() + "/tfsim_out/" + model.getName();
    }
};
