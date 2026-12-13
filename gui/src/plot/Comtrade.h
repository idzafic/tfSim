//
//  TFSimGUI - COMTRADE (IEEE C37.111 1999/2013) reader: ASCII, BINARY, BINARY32 and FLOAT32 data files.
//
#pragma once
#include <string>
#include <vector>

struct ComtradeChannel
{
    std::string name;
    std::string phase;
    std::string unit;
    double a = 1, b = 0;
    double primary = 1, secondary = 1;
    char ps = 'P';
    std::vector<double> values;  //primary values (a*x + b)
};

class Comtrade
{
public:
    std::string station;
    std::string device;
    std::string format;
    double frequency = 50;
    double sampleRate = 0;
    std::vector<double> tMs;     //time of each sample in ms
    std::vector<ComtradeChannel> analog;
    std::string error;

    //cfgPath: the .cfg file; the .dat file has the same name
    bool load(const std::string& cfgPath);
};
