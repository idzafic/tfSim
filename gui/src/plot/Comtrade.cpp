#include "Comtrade.h"
#include <fstream>
#include <sstream>
#include <cstring>
#include <cstdlib>
#include <cstdint>
#include <algorithm>

static std::vector<std::string> splitCsv(const std::string& line)
{
    std::vector<std::string> out;
    std::string cur;
    for (char c : line)
    {
        if (c == ',')
        {
            out.push_back(cur);
            cur.clear();
        }
        else if (c != '\r' && c != '\n')
            cur += c;
    }
    out.push_back(cur);
    for (auto& s : out)
    {
        size_t b = s.find_first_not_of(' ');
        size_t e = s.find_last_not_of(' ');
        s = (b == std::string::npos) ? "" : s.substr(b, e - b + 1);
    }
    return out;
}

static double toD(const std::string& s, double def = 0)
{
    if (s.empty())
        return def;
    char* end = nullptr;
    double d = strtod(s.c_str(), &end);
    return (end == s.c_str()) ? def : d;
}

bool Comtrade::load(const std::string& cfgPath)
{
    analog.clear();
    tMs.clear();
    error.clear();
    std::ifstream f(cfgPath);
    if (!f)
    {
        error = "Cannot open " + cfgPath;
        return false;
    }
    std::vector<std::string> lines;
    std::string ln;
    while (std::getline(f, ln))
    {
        if (!ln.empty() && ln.back() == '\r')
            ln.pop_back();
        lines.push_back(ln);
    }
    size_t li = 0;
    auto next = [&]() -> std::vector<std::string>
    {
        if (li >= lines.size())
            return {};
        return splitCsv(lines[li++]);
    };
    auto l1 = next();
    if (l1.size() >= 1) station = l1[0];
    if (l1.size() >= 2) device = l1[1];
    auto l2 = next();
    if (l2.size() < 3)
    {
        error = "Bad channel count line in " + cfgPath;
        return false;
    }
    int nA = atoi(l2[1].c_str());
    int nD = atoi(l2[2].c_str());
    for (int i = 0; i < nA; ++i)
    {
        auto c = next();
        if (c.size() < 10)
        {
            error = "Bad analog channel line in " + cfgPath;
            return false;
        }
        ComtradeChannel ch;
        ch.name = c[1];
        ch.phase = c[2];
        ch.unit = c[4];
        ch.a = toD(c[5], 1);
        ch.b = toD(c[6], 0);
        if (c.size() >= 13)
        {
            ch.primary = toD(c[10], 1);
            ch.secondary = toD(c[11], 1);
            ch.ps = c[12].empty() ? 'P' : (char) toupper((unsigned char) c[12][0]);
        }
        analog.push_back(ch);
    }
    for (int i = 0; i < nD; ++i)
        next();
    auto fl = next();
    frequency = fl.empty() ? 50 : toD(fl[0], 50);
    auto nr = next();
    int nRates = nr.empty() ? 0 : atoi(nr[0].c_str());
    long long nSamples = 0;
    sampleRate = 0;
    for (int i = 0; i < nRates; ++i)
    {
        auto r = next();
        if (r.size() >= 2)
        {
            if (i == 0)
                sampleRate = toD(r[0], 0);
            nSamples = atoll(r[1].c_str());
        }
    }
    if (nRates == 0)
    {
        auto r = next();
        if (r.size() >= 2)
            nSamples = atoll(r[1].c_str());
    }
    next(); //start time
    next(); //trigger time
    auto fmt = next();
    format = fmt.empty() ? "ASCII" : fmt[0];
    std::transform(format.begin(), format.end(), format.begin(), ::toupper);
    double timeMult = 1;
    auto tm = next();
    if (!tm.empty())
        timeMult = toD(tm[0], 1);
    if (timeMult <= 0)
        timeMult = 1;

    std::string datPath = cfgPath;
    if (datPath.size() > 4)
    {
        std::string ext = datPath.substr(datPath.size() - 4);
        datPath = datPath.substr(0, datPath.size() - 4) + ((ext == ".CFG") ? ".DAT" : ".dat");
    }
    std::vector<double> stamps;
    std::vector<std::vector<double>> raw((size_t) nA);
    if (format == "ASCII")
    {
        std::ifstream d(datPath);
        if (!d)
        {
            error = "Cannot open " + datPath;
            return false;
        }
        while (std::getline(d, ln))
        {
            auto v = splitCsv(ln);
            if (v.size() < (size_t) (2 + nA))
                continue;
            stamps.push_back(toD(v[1], 0));
            for (int i = 0; i < nA; ++i)
                raw[(size_t) i].push_back(toD(v[(size_t) (2 + i)], 0));
        }
    }
    else
    {
        size_t aBytes = 2;
        if (format == "BINARY32" || format == "FLOAT32")
            aBytes = 4;
        else if (format != "BINARY")
        {
            error = "Unknown COMTRADE data format " + format;
            return false;
        }
        size_t dWords = (size_t) ((nD + 15) / 16);
        size_t rec = 8 + aBytes * (size_t) nA + 2 * dWords;
        std::ifstream d(datPath, std::ios::binary);
        if (!d)
        {
            error = "Cannot open " + datPath;
            return false;
        }
        std::vector<char> buf(rec);
        while (d.read(buf.data(), (std::streamsize) rec))
        {
            uint32_t ts;
            memcpy(&ts, buf.data() + 4, 4);
            stamps.push_back((double) ts);
            for (int i = 0; i < nA; ++i)
            {
                const char* p = buf.data() + 8 + aBytes * (size_t) i;
                double x;
                if (aBytes == 2)
                {
                    int16_t v;
                    memcpy(&v, p, 2);
                    x = v;
                }
                else if (format == "FLOAT32")
                {
                    float v;
                    memcpy(&v, p, 4);
                    x = v;
                }
                else
                {
                    int32_t v;
                    memcpy(&v, p, 4);
                    x = v;
                }
                raw[(size_t) i].push_back(x);
            }
        }
    }
    size_t n = stamps.size();
    if (nSamples > 0 && (size_t) nSamples < n)
        n = (size_t) nSamples;
    if (n == 0)
    {
        error = "No samples in " + datPath;
        return false;
    }
    tMs.resize(n);
    for (size_t k = 0; k < n; ++k)
        tMs[k] = (sampleRate > 0) ? (1000.0 * (double) k / sampleRate) : stamps[k] * timeMult * 1e-3; //time stamps in us
    for (int i = 0; i < nA; ++i)
    {
        ComtradeChannel& ch = analog[(size_t) i];
        ch.values.resize(n);
        double ratio = (ch.ps == 'S' && ch.secondary != 0) ? ch.primary / ch.secondary : 1.0;
        for (size_t k = 0; k < n; ++k)
            ch.values[k] = (ch.a * raw[(size_t) i][k] + ch.b) * ratio;
    }
    return true;
}
