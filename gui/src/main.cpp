//
//  TFSimGUI - desktop front end for tfSim, the Transient Fault Simulator (transmission and distribution lines).
//
#include "Application.h"
#include <td/StringConverter.h>
#include <gui/WinMain.h>
#include "AppSettings.h"

int main(int argc, const char* argv[])
{
    Application app(argc, argv);
    auto appProperties = app.getProperties();
    td::String trLang = appProperties->getValue("translation", "EN");
    app.init(trLang);
    AppSettings::get().load(appProperties);
    return app.run();
}
