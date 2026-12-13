//
//  TFSimGUI - network model: the XML document plus the list of drawable elements of the network.
//
#pragma once
#include "XmlDoc.h"
#include "../solve/PowerFlow.h"
#include <string>
#include <vector>

//the order is the order of the property editors (PropertyEditors.h)
//Transformer, DCSource, Exciter, PSS and Governor belong to a source (Element::owner) and are selected on their own
enum class Kind : unsigned char {General = 0, Generator, IBR, Load, Line, Fault, SeriesComp, Arrester, IED, CT, VT,
                                 Transformer, DCSource, Exciter, PSS, Governor, Switch, Count};

struct Element
{
    Kind kind = Kind::General;
    std::string id;       //G1, I2, L1, LINE, FAULT, SC, SA_left, IED_left, CT_left, VT_left, S4 ...
    std::string side;     //left, right or empty
    std::string owner;    //switch, transformer, DC source, exciter, PSS, governor: id of their source (G1, FAULT ...)
    int slot = 0;         //row on the bus (0 generator, 1 IBR, 2 load)
};

struct Toggle
{
    std::string sw;
    double tMs = 0;
};

class NetworkModel
{
protected:
    XmlDoc _doc;
    std::string _fileName;
    std::string _untitledName; //name of a new network that has no file yet
    std::vector<Element> _elems;
    std::vector<Toggle> _toggles;
    bool _modified = false;
    PowerFlow _pf;

    void build();
    void parseTrips();

public:
    bool load(const std::string& fileName);
    //new network from XML text, without a file (Save asks for one)
    bool loadText(const std::string& xml, const std::string& untitledName);
    bool isUntitled() const { return _fileName.empty(); }
    bool save(const std::string& fileName);
    bool save() { return save(_fileName); }

    const std::string& getFileName() const { return _fileName; }
    std::string getName() const; //file name without folder and extension
    std::string getFolder() const;
    const std::string& getError() const { return _doc.getError(); }
    bool isModified() const { return _modified; }
    void setModified(bool m = true) { _modified = m; }

    //last power flow result of tfsim (shown on the network)
    PowerFlow& powerFlow() { return _pf; }
    const PowerFlow& powerFlow() const { return _pf; }

    XmlDoc& doc() { return _doc; }
    const XmlDoc& doc() const { return _doc; }
    const std::vector<Element>& elements() const { return _elems; }
    const Element* findElement(const std::string& id) const;

    //XML element of a drawable element (resolved on every call, edits can move text)
    int xmlOf(const Element& el) const;
    int root() const { return _doc.find("TFSim"); }
    //creates the missing children of a relative path, returns the element
    int ensurePath(int el, const char* relPath);
    //as xmlOf, but creates the XML element when it is missing (CT and VT: <Devices><CurrentTransformer side=..>,
    //IED: <Acquisition>); used before a property is written
    int ensureXmlOf(const Element& el);
    //tag of a part of a source chain (Transformer, DC, Exciter, PSS, Governor)
    static const char* partTag(Kind k);

    bool isInService(const Element& el) const;
    //removes use= from sources and fault branches (they are switched only), see the .cpp
    bool switchOnlyService();
    //energization from the switch states at time tMs (tMs < 0: initial states): a generator or IBR feeds the
    //network when it is in service and its switch is closed; the line ties both buses
    bool networkEnergized(double tMs = -1) const;
    bool isEnergized(const Element& el, double tMs = -1) const;
    //switch state at tMs (tMs < 0: initial state)
    bool switchClosed(const std::string& sw, double tMs) const { return tMs < 0 ? initialClosed(sw) : closedAt(sw, tMs); }
    //writes use="true|false"; for a switch it is the element the switch connects (fault: resistor or arc branch)
    bool setInService(const Element& el, bool inService);

    //switches and scenario
    std::vector<std::string> switchIds() const;
    bool initialClosed(const std::string& sw) const;
    void setInitialClosed(const std::string& sw, bool closed);
    bool closedAt(const std::string& sw, double tMs) const;
    const std::vector<Toggle>& toggles() const { return _toggles; }
    void setToggles(const std::vector<Toggle>& toggles);
    std::string tripsText() const;
    bool setTripsText(const std::string& txt, std::string* err = nullptr);
    std::string togglesOf(const std::string& sw) const;        //"20; 80"
    bool setTogglesOf(const std::string& sw, const std::string& times, std::string* err = nullptr);
    //switch of an element that is not in service (use="false"): toggling it has no meaning in tfsim
    bool isSwitchUsable(const std::string& sw) const;
    //message that says how to put the element of a switch in service
    std::string notInServiceMessage(const std::string& sw) const;
    //switches in the toggle list whose element is not in service (empty: all fine)
    std::vector<std::string> unusableToggledSwitches() const;
    //toggles later than the simulation duration (they would never happen)
    std::vector<Toggle> togglesAfterEnd() const;
    std::string afterEndMessage(const Toggle& t) const;

    double lineLength() const;
    double duration() const;
    double faultLocation() const;
    double seriesCompPosition() const;
    std::string faultType() const;
};
