//
//  TFSimGUI - checks the Python interpreter that runs tfsim: version (TFSIM_PY_REQUIRES) and the packages
//  numpy, scipy and matplotlib (TFSIM_PY_DEPS). Used at startup and by the About dialog.
//
#pragma once
#include <td/String.h>
#include <td/MutableString.h>
#include <filesystem>
#include <vector>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include "TFSimVersion.h"
#include "solve/PyRunner.h"

struct PythonInfo
{
    td::String exe;            //interpreter that was checked
    td::String version;        //e.g. 3.13.1, empty if the interpreter did not start
    int major = 0;
    int minor = 0;
    td::String numpy;          //version, or "-" when missing
    td::String scipy;
    td::String matplotlib;
    td::String tfsim;          //version of the tfsim package found with the tfsim folder ("-" when missing)
    td::String output;         //console output (for the error report)
    bool checked = false;

    bool found() const { return !version.isEmpty(); }

    bool versionOK() const
    {
        return found() && (major > TFSIM_PY_MIN_MAJOR || (major == TFSIM_PY_MIN_MAJOR && minor >= TFSIM_PY_MIN_MINOR));
    }

    static bool has(const td::String& v) { return !v.isEmpty() && !v.compareConstStr("-"); }

    bool packagesOK() const { return has(numpy) && has(scipy) && has(matplotlib); }

    bool ok() const { return versionOK() && packagesOK(); }

    //missing packages, separated by spaces (for the pip / apt hint)
    td::String missingPackages(bool debianNames) const
    {
        td::MutableString s;
        s.reserve(64);
        const char* names[] = {"numpy", "scipy", "matplotlib"};
        const td::String* vers[] = {&numpy, &scipy, &matplotlib};
        for (int i = 0; i < 3; ++i)
        {
            if (has(*vers[i]))
                continue;
            if (s.length() > 0)
                s += " ";
            if (debianNames)
                s += "python3-";
            s += names[i];
        }
        return s.getString().clone();
    }

    //one line for the status bar / About dialog
    td::String summary() const
    {
        td::String s;
        if (!found())
            s.format("not found (%s)", exe.c_str());
        else
            s.format("Python %s, numpy %s, scipy %s, matplotlib %s", version.c_str(), has(numpy) ? numpy.c_str() : "missing",
                     has(scipy) ? scipy.c_str() : "missing", has(matplotlib) ? matplotlib.c_str() : "missing");
        return s;
    }

    //what is wrong and how to fix it (empty if ok)
    td::String problem() const
    {
        if (ok())
            return td::String();
        td::MutableString s;
        s.reserve(1024);
        if (!found())
        {
            s.appendFormat("Python could not be started with:\n%s\n\n", exe.c_str());
        }
        else if (!versionOK())
        {
            s.appendFormat("%s is Python %s. tfSim needs Python %s.\n\n", exe.c_str(), version.c_str(), TFSIM_PY_REQUIRES);
        }
        else
        {
            s.appendFormat("Python %s (%s) lacks: %s\n\n", version.c_str(), exe.c_str(), missingPackages(false).c_str());
        }
        if (!versionOK())
        {
#if defined(MU_WINDOWS)
            s.appendFormat("Install Python %s from https://www.python.org/downloads/ (tick \"Add python.exe to PATH\")", TFSIM_PY_REQUIRES);
#elif defined(MU_MACOS)
            s.appendFormat("Install Python %s from https://www.python.org/downloads/ or with Homebrew (brew install python)", TFSIM_PY_REQUIRES);
#else
            s.appendFormat("Install Python %s with the package manager (sudo apt install python3 python3-numpy python3-scipy python3-matplotlib)", TFSIM_PY_REQUIRES);
#endif
            s.appendFormat(", then the packages: python3 -m pip install \"numpy\" \"scipy\" \"matplotlib\" (%s).\n", TFSIM_PY_DEPS);
        }
        else
        {
#if defined(MU_WINDOWS)
            s.appendFormat("Install them with:\n\"%s\" -m pip install %s\n", exe.c_str(), missingPackages(false).c_str());
#elif defined(MU_MACOS)
            s.appendFormat("Install them with:\n\"%s\" -m pip install %s\n", exe.c_str(), missingPackages(false).c_str());
#else
            s.appendFormat("Install them with:\nsudo apt install %s\nor: \"%s\" -m pip install --user %s\n", missingPackages(true).c_str(),
                           exe.c_str(), missingPackages(false).c_str());
#endif
            s.appendFormat("Required: %s.\n", TFSIM_PY_DEPS);
        }
        s += "\nAnother interpreter can be selected in the General settings of a network (Python executable).";
        return s.getString().clone();
    }
};

class PythonEnv
{
    //value after "<key> " in the output, up to the end of the line
    static td::String valueOf(const td::String& out, const char* key)
    {
        const char* p = std::strstr(out.c_str(), key);
        if (!p)
            return td::String();
        p += std::strlen(key);
        while (*p == ' ')
            ++p;
        const char* e = p;
        while (*e && *e != '\n' && *e != '\r' && *e != ' ')
            ++e;
        return td::String(p, (size_t) (e - p));
    }

public:
    //runs the interpreter once (blocking, about a second when numpy and scipy are imported)
    static PythonInfo check(const td::String& python, const td::String& tfsimSrc)
    {
        PythonInfo info;
        info.exe = python;
        info.checked = true;
        //one line, only single quotes inside: the same text works in sh and in cmd.exe
        const char* code =
            "import sys, importlib.util as u; print('TFSIM_PY', sys.version.split()[0]); "
            "[print('TFSIM_MOD_' + m, (getattr(__import__(m), '__version__', '?') if u.find_spec(m) else '-')) "
            "for m in ('numpy', 'scipy', 'matplotlib', 'tfsim')]";
        td::MutableString cmd;
        cmd.reserve(python.length() + tfsimSrc.length() + 512);
#ifdef MU_WINDOWS
        cmd += "\"";
        if (!tfsimSrc.isEmpty())
            cmd.appendFormat("set \"PYTHONPATH=%s\" && ", tfsimSrc.c_str());
        cmd.appendFormat("\"%s\" -c \"%s\" 2>&1", python.c_str(), code);
        cmd += "\"";
#else
        if (!tfsimSrc.isEmpty())
            cmd.appendFormat("PYTHONPATH=\"%s\" ", tfsimSrc.c_str());
        cmd.appendFormat("\"%s\" -c \"%s\" 2>&1", python.c_str(), code);
#endif
        td::String c = cmd.getString().clone();
        FILE* p = TFSIM_POPEN(c.c_str(), "r");
        if (!p)
            return info;
        td::MutableString out;
        out.reserve(1024);
        td::MutableString line;
        line.reserve(256);
        while (PyRunner::readLine(p, line))
            out += line.getString();
        TFSIM_PCLOSE(p);
        info.output = out.getString().clone();
        info.version = valueOf(info.output, "TFSIM_PY ");
        if (!info.version.isEmpty())
        {
            const char* v = info.version.c_str();
            char* e = nullptr;
            info.major = (int) std::strtol(v, &e, 10);
            if (e && *e == '.')
                info.minor = (int) std::strtol(e + 1, nullptr, 10);
        }
        info.numpy = valueOf(info.output, "TFSIM_MOD_numpy ");
        info.scipy = valueOf(info.output, "TFSIM_MOD_scipy ");
        info.matplotlib = valueOf(info.output, "TFSIM_MOD_matplotlib ");
        info.tfsim = valueOf(info.output, "TFSIM_MOD_tfsim ");
        return info;
    }

    //interpreters to try, best guesses first (the configured one is checked before these)
    static std::vector<td::String> candidates()
    {
        namespace fs = std::filesystem;
        std::vector<td::String> v;
        std::error_code ec;
#if defined(MU_WINDOWS)
        v.push_back(td::String("python"));
        v.push_back(td::String("py"));
        const char* roots[] = {"LOCALAPPDATA", "ProgramFiles"};
        for (const char* r : roots)
        {
            const char* base = std::getenv(r);
            if (!base)
                continue;
            fs::path dir = fs::path(base);
            if (r[0] == 'L')
                dir /= "Programs";
            dir /= "Python";
            std::vector<fs::path> found;
            for (const auto& e : fs::directory_iterator(dir, ec))
            {
                fs::path exe = e.path() / "python.exe";
                if (fs::exists(exe, ec))
                    found.push_back(exe);
            }
            //Python314 before Python313 ...
            std::sort(found.begin(), found.end(), [](const fs::path& a, const fs::path& b) { return a.string() > b.string(); });
            for (const auto& f : found)
                v.push_back(td::String(f));
        }
#else
#if defined(MU_MACOS)
        for (int minor = 20; minor >= TFSIM_PY_MIN_MINOR; --minor)
        {
            td::String p;
            p.format("/Library/Frameworks/Python.framework/Versions/3.%d/bin/python3.%d", minor, minor);
            if (fs::exists(p.c_str(), ec))
                v.push_back(p);
        }
        const char* fixed[] = {"/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"};
#else
        const char* fixed[] = {"/usr/bin/python3", "/usr/local/bin/python3", "/bin/python3"};
#endif
        for (const char* c : fixed)
            if (fs::exists(c, ec))
                v.push_back(td::String(c));
        //a virtual environment or conda in the home folder
        if (const char* home = std::getenv("HOME"))
        {
            const char* rel[] = {"/.venv/bin/python3", "/miniconda3/bin/python3", "/anaconda3/bin/python3", "/miniforge3/bin/python3"};
            for (const char* r : rel)
            {
                td::String p;
                p.format("%s%s", home, r);
                if (fs::exists(p.c_str(), ec))
                    v.push_back(p);
            }
        }
#endif
        return v;
    }

    //first candidate that satisfies the requirements (found() is false if there is none)
    static PythonInfo findSuitable(const td::String& skip, const td::String& tfsimSrc)
    {
        for (const auto& c : candidates())
        {
            if (c == skip)
                continue;
            PythonInfo info = check(c, tfsimSrc);
            if (info.ok())
                return info;
        }
        return PythonInfo();
    }
};
