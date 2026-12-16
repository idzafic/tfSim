//
//  TFSimGUI - runs "python -m tfsim.cli run <xml> --out-dir <dir> --tag <name>" in a worker thread and
//  reports the exit code and the console output on the GUI thread.
//
#pragma once
#include <gui/Thread.h>
#include <td/String.h>
#include <td/MutableString.h>
#include <thread>
#include <functional>
#include <cstdio>
#include <filesystem>
#include <vector>
#include <algorithm>
#include <chrono>
#include <cstring>
#include <cstdlib>

#ifdef MU_WINDOWS
#define TFSIM_POPEN _popen
#define TFSIM_PCLOSE _pclose
#else
#include <sys/wait.h>
#define TFSIM_POPEN popen
#define TFSIM_PCLOSE pclose
#endif

struct SolveJob
{
    td::String python;
    td::String tfsimSrc;
    td::String xmlFile;
    td::String outDir;
    td::String tag;
    bool pfOnly = false;   //power flow only (--pf-only), no time simulation
};

//progress reported by "tfsim run --progress": TFSIM_PROGRESS <fraction> <phase> [<t_ms>/<duration_ms>]
struct SolveProgress
{
    double fraction = 0;
    td::String phase;      //pf, init, sim, write, done
    double tMs = 0;
    double durationMs = 0;
};

struct SolveResult
{
    int exitCode = -1;
    td::String output;
    td::String cfgLeft;
    td::String cfgRight;
    td::String pfJson;     //<tag>_powerflow.json written by this run
    double seconds = 0;
};

class PyRunner
{
public:
    static td::String args(const SolveJob& job)
    {
        td::String a;
        a.format(" -m tfsim.cli run \"%s\" --out-dir \"%s\" --tag \"%s\"%s --progress 2>&1", job.xmlFile.c_str(),
                 job.outDir.c_str(), job.tag.c_str(), job.pfOnly ? " --pf-only" : "");
        return a;
    }

    static td::String pfFile(const td::String& outDir, const td::String& tag)
    {
        td::String f;
        f.format("%s/%s_powerflow.json", outDir.c_str(), tag.c_str());
        return f;
    }

    static td::String command(const SolveJob& job)
    {
        td::MutableString cmd;
        cmd.reserve(job.python.length() + job.tfsimSrc.length() + job.xmlFile.length() + 2 * job.outDir.length() + 128);
#ifdef MU_WINDOWS
        cmd += "\"";
        if (!job.tfsimSrc.isEmpty())
            cmd.appendFormat("set \"PYTHONPATH=%s\" && ", job.tfsimSrc.c_str());
        cmd.appendFormat("\"%s\"", job.python.c_str());
        cmd += args(job);
        cmd += "\"";
#else
        if (!job.tfsimSrc.isEmpty())
            cmd.appendFormat("PYTHONPATH=\"%s\" ", job.tfsimSrc.c_str());
        cmd.appendFormat("\"%s\"", job.python.c_str());
        cmd += args(job);
#endif
        return cmd.getString().clone();
    }

    //newest <tag>_*_LEFT.cfg in outDir (the name carries the sample rate and bit depth)
    static td::String findRecord(const td::String& outDir, const td::String& tag, const char* terminal)
    {
        namespace fs = std::filesystem;
        std::error_code ec;
        td::String best;
        fs::file_time_type bestTime;
        td::String prefix, suffix;
        prefix.format("%s_", tag.c_str());
        suffix.format("_%s.cfg", terminal);
        for (const auto& e : fs::directory_iterator(fs::path(outDir.c_str()), ec))
        {
            td::String fn(e.path().filename());
            if (fn.length() <= suffix.length() || !fn.beginsWith(prefix) || !fn.endsWith(suffix))
                continue;
            auto t = fs::last_write_time(e.path(), ec);
            if (best.isEmpty() || t > bestTime)
            {
                best = td::String(e.path());
                bestTime = t;
            }
        }
        return best;
    }

    static bool parseProgress(const char* line, SolveProgress& p)
    {
        const char* key = "TFSIM_PROGRESS ";
        const char* s = std::strstr(line, key);
        if (!s)
            return false;
        s += std::strlen(key);
        char* end = nullptr;
        p.fraction = std::strtod(s, &end);
        if (end == s)
            return false;
        s = end;
        while (*s == ' ')
            ++s;
        const char* ph = s;
        while (*s && *s != ' ' && *s != '\n' && *s != '\r')
            ++s;
        p.phase = td::String(ph, (size_t) (s - ph));
        p.tMs = p.durationMs = 0;
        double t = std::strtod(s, &end);
        if (end != s)
        {
            p.tMs = t;
            s = end;
            if (*s == '/')
            {
                ++s;
                double d = std::strtod(s, &end);
                if (end != s)
                    p.durationMs = d;
            }
        }
        return true;
    }

    //one line of the process output (with its new line), false at the end
    static bool readLine(FILE* f, td::MutableString& line)
    {
        line.reset();
        int c;
        bool any = false;
        while ((c = fgetc(f)) != EOF)
        {
            any = true;
            line.append((char) c);
            if (c == '\n')
                break;
        }
        return any;
    }

    //onProgress (optional) is called on the worker thread
    static SolveResult runBlocking(const SolveJob& job, const std::function<void(const SolveProgress&)>& onProgress = nullptr)
    {
        SolveResult res;
        auto t0 = std::chrono::steady_clock::now();
        std::error_code ec;
        std::filesystem::create_directories(std::filesystem::path(job.outDir.c_str()), ec);
        td::String cmd = command(job);
        td::MutableString out;
        out.reserve(4096);
        out.appendFormat("$ %s\n", cmd.c_str());
        FILE* p = TFSIM_POPEN(cmd.c_str(), "r");
        if (!p)
        {
            out += "Cannot start the Python process.\n";
            res.output = out.getString().clone();
            return res;
        }
        td::MutableString line;
        line.reserve(512);
        while (readLine(p, line))
        {
            SolveProgress pr;
            if (parseProgress(line.c_str(), pr))
            {
                if (onProgress)
                    onProgress(pr);
                continue;   //not part of the console output shown on errors
            }
            out += line.getString();
        }
        int st = TFSIM_PCLOSE(p);
#ifdef MU_WINDOWS
        res.exitCode = st;
#else
        res.exitCode = WIFEXITED(st) ? WEXITSTATUS(st) : -1;
#endif
        res.output = out.getString().clone();
        res.seconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
        if (res.exitCode == 0)
        {
            if (!job.pfOnly)
            {
                res.cfgLeft = findRecord(job.outDir, job.tag, "LEFT");
                res.cfgRight = findRecord(job.outDir, job.tag, "RIGHT");
            }
            td::String pf = pfFile(job.outDir, job.tag);
            if (std::filesystem::exists(std::filesystem::path(pf.c_str()), ec))
                res.pfJson = pf;
        }
        return res;
    }

    //onDone and onProgress run on the GUI thread
    static void runAsync(const SolveJob& job, const std::function<void(const SolveResult&)>& onDone,
                         const std::function<void(const SolveProgress&)>& onProgress = nullptr)
    {
        std::thread([job, onDone, onProgress]()
        {
            double lastF = -1;
            td::String lastPhase;
            auto fwd = [&](const SolveProgress& p)
            {
                if (!onProgress)
                    return;
                //at most every half percent, and at every phase change
                if (p.phase == lastPhase && p.fraction - lastF < 0.005)
                    return;
                lastF = p.fraction;
                lastPhase = p.phase;
                gui::thread::asyncExecInMainThread([p, onProgress]() { onProgress(p); });
            };
            SolveResult res = runBlocking(job, fwd);
            gui::thread::asyncExecInMainThread([res, onDone]()
            {
                onDone(res);
            });
        }).detach();
    }
};
