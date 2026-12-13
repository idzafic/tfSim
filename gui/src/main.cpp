//
//  TFSimGUI - desktop front end for the tfsim transmission line fault simulator.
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
