#include "Comtrade.h"
#include <fstream>
#include <cstring>
#include <cstdlib>
#include <cstdint>
#include <cctype>

//whole file into memory, false when it cannot be opened
static bool readFile(const td::String& path, std::vector<char>& data)
{
    std::ifstream f(path.c_str(), std::ios::binary);
    if (!f)
        return false;
    f.seekg(0, std::ios::end);
    std::streamoff n = f.tellg();
    f.seekg(0, std::ios::beg);
    data.resize((size_t) (n > 0 ? n : 0));
    if (n > 0)
        f.read(data.data(), n);
    return true;
}

//text lines of a file buffer (without \r\n)
static void splitLines(const std::vector<char>& data, std::vector<td::String>& lines)
{
    const char* p = data.data();
    const char* end = p + data.size();
    while (p < end)
    {
        const char* b = p;
        while (p < end && *p != '\n')
            ++p;
        const char* e = p;
        if (e > b && e[-1] == '\r')
            --e;
        lines.push_back(td::String(b, (size_t) (e - b)));
        if (p < end)
            ++p;
    }
}

//comma separated fields of one line, spaces trimmed
static std::vector<td::String> splitCsv(const td::String& line)
{
    std::vector<td::String> out;
    const char* p = line.c_str();
    const char* end = p + line.length();
    for (;;)
    {
        const char* b = p;
        while (p < end && *p != ',')
            ++p;
        const char* e = p;
        while (b < e && (*b == ' ' || *b == '\r' || *b == '\n'))
            ++b;
        while (e > b && (e[-1] == ' ' || e[-1] == '\r' || e[-1] == '\n'))
            --e;
        out.push_back(td::String(b, (size_t) (e - b)));
        if (p >= end)
            break;
        ++p;
    }
    return out;
}

static double toD(const td::String& s, double def = 0)
{
    if (s.isEmpty())
        return def;
    char* end = nullptr;
    double d = strtod(s.c_str(), &end);
    return (end == s.c_str()) ? def : d;
}

bool Comtrade::load(const td::String& cfgPath)
{
    analog.clear();
    tMs.clear();
    error = td::String();
    std::vector<char> data;
    if (!readFile(cfgPath, data))
    {
        error.format("Cannot open %s", cfgPath.c_str());
        return false;
    }
    std::vector<td::String> lines;
    splitLines(data, lines);
    size_t li = 0;
    auto next = [&]() -> std::vector<td::String>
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
        error.format("Bad channel count line in %s", cfgPath.c_str());
        return false;
    }
    int nA = atoi(l2[1].c_str());
    int nD = atoi(l2[2].c_str());
    for (int i = 0; i < nA; ++i)
    {
        auto c = next();
        if (c.size() < 10)
        {
            error.format("Bad analog channel line in %s", cfgPath.c_str());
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
            ch.ps = c[12].isEmpty() ? 'P' : (char) toupper((unsigned char) c[12].c_str()[0]);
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
    format = fmt.empty() ? td::String("ASCII") : fmt[0];
    format.toUpper();
    double timeMult = 1;
    auto tm = next();
    if (!tm.empty())
        timeMult = toD(tm[0], 1);
    if (timeMult <= 0)
        timeMult = 1;

    td::String datPath = cfgPath;
    size_t cl = cfgPath.length();
    if (cl > 4)
    {
        bool upper = (std::strcmp(cfgPath.c_str() + cl - 4, ".CFG") == 0);
        datPath.format("%.*s%s", (int) (cl - 4), cfgPath.c_str(), upper ? ".DAT" : ".dat");
    }
    std::vector<double> stamps;
    std::vector<std::vector<double>> raw((size_t) nA);
    std::vector<char> dat;
    if (!readFile(datPath, dat))
    {
        error.format("Cannot open %s", datPath.c_str());
        return false;
    }
    if (format.compareConstStr("ASCII"))
    {
        std::vector<td::String> dl;
        splitLines(dat, dl);
        for (const auto& ln : dl)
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
        bool f32 = format.compareConstStr("FLOAT32");
        size_t aBytes = 2;
        if (format.compareConstStr("BINARY32") || f32)
            aBytes = 4;
        else if (!format.compareConstStr("BINARY"))
        {
            error.format("Unknown COMTRADE data format %s", format.c_str());
            return false;
        }
        size_t dWords = (size_t) ((nD + 15) / 16);
        size_t rec = 8 + aBytes * (size_t) nA + 2 * dWords;
        for (size_t off = 0; off + rec <= dat.size(); off += rec)
        {
            const char* r = dat.data() + off;
            uint32_t ts;
            memcpy(&ts, r + 4, 4);
            stamps.push_back((double) ts);
            for (int i = 0; i < nA; ++i)
            {
                const char* p = r + 8 + aBytes * (size_t) i;
                double x;
                if (aBytes == 2)
                {
                    int16_t v;
                    memcpy(&v, p, 2);
                    x = v;
                }
                else if (f32)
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
        error.format("No samples in %s", datPath.c_str());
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
