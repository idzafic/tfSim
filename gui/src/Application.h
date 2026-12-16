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
    std::vector<td::String> _filesToOpen;
public:
    Application(int argc, const char** argv)
    : gui::Application(argc, argv)
    {
        for (int i = 1; i < argc; ++i)
        {
            td::String a(argv[i]);
            if (a.length() > 4 && a.endsWith(".xml"))
                _filesToOpen.push_back(a);
        }
    }
};
