//
//  TFSimGUI - application wide settings (Python interpreter and the tfsim source folder).
//  An installed app carries the tfsim Python package in its resources (<res>/python/tfsim) and the examples
//  in <res>/examples; a development build uses the source tree (TFSIM_SRC_DIR, TFSIM_GUI_DIR).
//
#pragma once
#include <mu/IAppProperties.h>
#include <mu/IApplication.h>
#include <td/String.h>
#include <td/MutableString.h>
#include <filesystem>
#include <cstdio>
#include <cstring>
#include <vector>
#include <algorithm>
#include <cstdlib>
#include "model/NetworkModel.h"
#ifdef MU_WINDOWS
#include <io.h>
#else
#include <unistd.h>
#endif

#ifndef TFSIM_SRC_DIR
#define TFSIM_SRC_DIR ""
#endif
#ifndef TFSIM_GUI_DIR
#define TFSIM_GUI_DIR ""
#endif

struct ExampleFile
{
    td::String label;   //"networks/petersen"
    td::String path;
};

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

    //resource folder of the running app (bundle Resources, share/<app>, or the -devResPath folder)
    static std::filesystem::path resPath()
    {
        auto pApp = mu::IApplication::getApplication();
        if (!pApp)
            return std::filesystem::path();
        return std::filesystem::path(pApp->getResPath().string());
    }

    static bool isTfsimSrc(const td::String& dir)
    {
        if (dir.isEmpty())
            return false;
        std::error_code ec;
        return std::filesystem::exists(std::filesystem::path(dir.c_str()) / "tfsim" / "api.py", ec);
    }

    //tfsim package installed with the app (<res>/python), empty in a development build
    static td::String bundledSrc()
    {
        namespace fs = std::filesystem;
        std::error_code ec;
        fs::path p = resPath() / "python";
        if (fs::exists(p / "tfsim" / "api.py", ec))
            return td::String(p);
        return td::String();
    }

    static td::String defaultSrc()
    {
        td::String b = bundledSrc();
        if (!b.isEmpty())
            return b;
        namespace fs = std::filesystem;
        std::error_code ec;
        fs::path p(TFSIM_SRC_DIR);
        if (!p.empty() && fs::exists(p / "tfsim" / "api.py", ec))
            return td::String(fs::weakly_canonical(p, ec));
        return td::String();
    }

    //tfsim version of a source folder (__version__ line of tfsim/__init__.py)
    static td::String srcVersion(const td::String& dir)
    {
        if (dir.isEmpty())
            return td::String();
        std::filesystem::path f = std::filesystem::path(dir.c_str()) / "tfsim" / "__init__.py";
        FILE* fp = std::fopen(f.string().c_str(), "rb");
        if (!fp)
            return td::String();
        td::MutableString s;
        s.reserve(2048);
        int c;
        while ((c = std::fgetc(fp)) != EOF && s.length() < 8192)
            s.append((char) c);
        std::fclose(fp);
        td::String txt = s.getString().clone();
        const char* p = std::strstr(txt.c_str(), "__version__");
        if (!p)
            return td::String();
        const char* q1 = std::strchr(p, '"');
        if (!q1)
            return td::String();
        const char* q2 = std::strchr(q1 + 1, '"');
        if (!q2)
            return td::String();
        return td::String(q1 + 1, (size_t) (q2 - q1 - 1));
    }

    //example networks: <res>/examples/{networks,demos/configs} when installed, else the source tree
    static std::vector<ExampleFile> examples()
    {
        namespace fs = std::filesystem;
        std::error_code ec;
        std::vector<ExampleFile> v;
        std::vector<std::pair<td::String, fs::path>> dirs;
        fs::path inst = resPath() / "examples";
        if (fs::exists(inst, ec))
        {
            dirs.push_back({td::String("networks"), inst / "networks"});
            dirs.push_back({td::String("demos"), inst / "demos" / "configs"});
        }
        else if (td::String(TFSIM_GUI_DIR).length() > 0)
        {
            fs::path g(TFSIM_GUI_DIR);
            dirs.push_back({td::String("networks"), g / "examples"});
            dirs.push_back({td::String("demos"), g / ".." / "examples" / "demos" / "configs"});
        }
        for (const auto& d : dirs)
        {
            std::vector<fs::path> files;
            for (const auto& e : fs::directory_iterator(d.second, ec))
                if (e.path().extension() == ".xml")
                    files.push_back(e.path());
            std::sort(files.begin(), files.end());
            for (const auto& f : files)
            {
                ExampleFile ex;
                ex.label.format("%s/%s", d.first.c_str(), td::String(f.stem()).c_str());
                ex.path = td::String(fs::weakly_canonical(f, ec));
                v.push_back(ex);
            }
        }
        return v;
    }

    void load(mu::IAppProperties* props)
    {
        _props = props;
        python = defaultPython();
        tfsimSrc = defaultSrc();
        if (_props)
        {
            python = _props->getValue("tfsim/python", python.c_str());
            td::String src = _props->getValue("tfsim/src", tfsimSrc.c_str());
            //a folder saved by another build (moved or deleted source tree) is replaced by the default
            if (isTfsimSrc(src))
                tfsimSrc = src;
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

    static bool canWrite(const td::String& folder)
    {
        if (folder.isEmpty())
            return false;
        //the examples inside the installed app are read only (and must stay unchanged)
        namespace fs = std::filesystem;
        std::error_code ec;
        fs::path res = fs::weakly_canonical(resPath(), ec);
        fs::path f = fs::weakly_canonical(fs::path(folder.c_str()), ec);
        if (!res.empty() && td::String(f).beginsWith(td::String(res).c_str()) && !bundledSrc().isEmpty())
            return false;
#ifdef MU_WINDOWS
        return _access(folder.c_str(), 2) == 0;
#else
        return access(folder.c_str(), W_OK) == 0;
#endif
    }

    //folder for results when the network folder is read only: <Documents>/tfSim
    static td::String userOutRoot()
    {
#ifdef MU_WINDOWS
        const char* home = std::getenv("USERPROFILE");
#else
        const char* home = std::getenv("HOME");
#endif
        namespace fs = std::filesystem;
        std::error_code ec;
        fs::path h(home ? home : ".");
        if (fs::exists(h / "Documents", ec))
            h /= "Documents";
        return td::String(h / "tfSim");
    }

    static td::String outDir(const NetworkModel& model)
    {
        td::String d;
        if (canWrite(model.getFolder()))
            d.format("%s/tfsim_out/%s", model.getFolder().c_str(), model.getName().c_str());
        else
            d.format("%s/tfsim_out/%s", userOutRoot().c_str(), model.getName().c_str());
        return d;
    }
};
