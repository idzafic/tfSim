//
//  TFSimGUI
//
#pragma once
#include <gui/Application.h>
#include "MainWindow.h"

class Application : public gui::Application
{
protected:
    gui::Window* createInitialWindow() override
    {
        return new MainWindow(_filesToOpen);
    }
    std::vector<std::string> _filesToOpen;
public:
    Application(int argc, const char** argv)
    : gui::Application(argc, argv)
    {
        for (int i = 1; i < argc; ++i)
        {
            std::string a(argv[i]);
            if (a.size() > 4 && a.compare(a.size() - 4, 4, ".xml") == 0)
                _filesToOpen.push_back(a);
        }
    }
};
