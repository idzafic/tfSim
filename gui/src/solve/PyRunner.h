//
//  TFSimGUI - runs "python -m tfsim.cli run <xml> --out-dir <dir> --tag <name>" in a worker thread and
//  reports the exit code and the console output on the GUI thread.
//
#pragma once
#include <gui/Thread.h>
#include <string>
#include <thread>
#include <functional>
#include <cstdio>
#include <filesystem>
#include <vector>
#include <algorithm>
#include <chrono>
#include <cstring>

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
    std::string python;
    std::string tfsimSrc;
    std::string xmlFile;
    std::string outDir;
    std::string tag;
    bool pfOnly = false;   //power flow only (--pf-only), no time simulation
};

//progress reported by "tfsim run --progress": TFSIM_PROGRESS <fraction> <phase> [<t_ms>/<duration_ms>]
struct SolveProgress
{
    double fraction = 0;
    std::string phase;     //pf, init, sim, write, done
    double tMs = 0;
    double durationMs = 0;
};

struct SolveResult
{
    int exitCode = -1;
    std::string output;
    std::string cfgLeft;
    std::string cfgRight;
    std::string pfJson;    //<tag>_powerflow.json written by this run
    double seconds = 0;
};

class PyRunner
{
public:
    static std::string quote(const std::string& s)
    {
        return "\"" + s + "\"";
    }

    static std::string args(const SolveJob& job)
    {
        std::string a = " -m tfsim.cli run " + quote(job.xmlFile) + " --out-dir " + quote(job.outDir) + " --tag " + quote(job.tag);
        if (job.pfOnly)
            a += " --pf-only";
        return a + " --progress 2>&1";
    }

    static std::string pfFile(const std::string& outDir, const std::string& tag)
    {
        return outDir + "/" + tag + "_powerflow.json";
    }

    static std::string command(const SolveJob& job)
    {
        std::string cmd;
#ifdef MU_WINDOWS
        if (!job.tfsimSrc.empty())
            cmd = "set \"PYTHONPATH=" + job.tfsimSrc + "\" && ";
        cmd += quote(job.python) + args(job);
        cmd = "\"" + cmd + "\"";
#else
        if (!job.tfsimSrc.empty())
            cmd = "PYTHONPATH=" + quote(job.tfsimSrc) + " ";
        cmd += quote(job.python) + args(job);
#endif
        return cmd;
    }

    //newest <tag>_*_LEFT.cfg in outDir (the name carries the sample rate and bit depth)
    static std::string findRecord(const std::string& outDir, const std::string& tag, const char* terminal)
    {
        namespace fs = std::filesystem;
        std::error_code ec;
        std::string best;
        fs::file_time_type bestTime;
        std::string suffix = std::string("_") + terminal + ".cfg";
        for (const auto& e : fs::directory_iterator(outDir, ec))
        {
            std::string fn = e.path().filename().string();
            if (fn.size() <= suffix.size() || fn.compare(0, tag.size() + 1, tag + "_") != 0)
                continue;
            if (fn.compare(fn.size() - suffix.size(), suffix.size(), suffix) != 0)
                continue;
            auto t = fs::last_write_time(e.path(), ec);
            if (best.empty() || t > bestTime)
            {
                best = e.path().string();
                bestTime = t;
            }
        }
        return best;
    }

    static bool parseProgress(const char* line, SolveProgress& p)
    {
        static const char key[] = "TFSIM_PROGRESS ";
        const char* s = std::strstr(line, key);
        if (!s)
            return false;
        s += sizeof(key) - 1;
        char phase[32] = {0};
        double t = 0, d = 0;
        int n = std::sscanf(s, "%lf %31s %lf/%lf", &p.fraction, phase, &t, &d);
        if (n < 1)
            return false;
        p.phase = phase;
        p.tMs = (n >= 3) ? t : 0;
        p.durationMs = (n >= 4) ? d : 0;
        return true;
    }

    //onProgress (optional) is called on the worker thread
    static SolveResult runBlocking(const SolveJob& job, const std::function<void(const SolveProgress&)>& onProgress = nullptr)
    {
        SolveResult res;
        auto t0 = std::chrono::steady_clock::now();
        std::error_code ec;
        std::filesystem::create_directories(job.outDir, ec);
        std::string cmd = command(job);
        res.output = "$ " + cmd + "\n";
        FILE* p = TFSIM_POPEN(cmd.c_str(), "r");
        if (!p)
        {
            res.output += "Cannot start the Python process.\n";
            return res;
        }
        char buf[512];
        while (fgets(buf, sizeof(buf), p))
        {
            SolveProgress pr;
            if (parseProgress(buf, pr))
            {
                if (onProgress)
                    onProgress(pr);
                continue;   //not part of the console output shown on errors
            }
            res.output += buf;
        }
        int st = TFSIM_PCLOSE(p);
#ifdef MU_WINDOWS
        res.exitCode = st;
#else
        res.exitCode = WIFEXITED(st) ? WEXITSTATUS(st) : -1;
#endif
        res.seconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
        if (res.exitCode == 0)
        {
            if (!job.pfOnly)
            {
                res.cfgLeft = findRecord(job.outDir, job.tag, "LEFT");
                res.cfgRight = findRecord(job.outDir, job.tag, "RIGHT");
            }
            std::string pf = pfFile(job.outDir, job.tag);
            if (std::filesystem::exists(pf, ec))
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
            std::string lastPhase;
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
