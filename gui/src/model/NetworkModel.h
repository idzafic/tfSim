//
//  TFSimGUI - network model: the XML document plus the list of drawable elements of the network.
//
#pragma once
#include "XmlDoc.h"
#include "../solve/PowerFlow.h"
#include <td/String.h>
#include <vector>

//the order is the order of the property editors (PropertyEditors.h)
//Transformer, DCSource, Exciter, PSS, Governor and Pi belong to a source (Element::owner) and are selected on their own
enum class Kind : unsigned char {General = 0, Generator, IBR, Load, Line, Fault, SeriesComp, Arrester, IED, CT, VT,
                                 Transformer, DCSource, Exciter, PSS, Governor, Pi, Switch, Count};

struct Element
{
    Kind kind = Kind::General;
    td::String id;       //G1, I2, L1, LINE, FAULT, SC, SA_left, IED_left, CT_left, VT_left, S7 ...
    td::String side;     //left, right or empty
    td::String owner;    //switch, transformer, DC source, exciter, PSS, governor: id of their source (G1, FAULT ...)
    int slot = 0;         //row on the bus as in Figure 1 (0 IBR, 1 generator, 2 load); fault: 0 resistor, 1 arc
};

struct Toggle
{
    td::String sw;
    double tMs = 0;
};

class NetworkModel
{
protected:
    XmlDoc _doc;
    td::String _fileName;
    td::String _untitledName; //name of a new network that has no file yet
    std::vector<Element> _elems;
    std::vector<Toggle> _toggles;
    bool _modified = false;
    PowerFlow _pf;

    void build();
    void parseTrips();

public:
    bool load(const td::String& fileName);
    //new network from XML text, without a file (Save asks for one)
    bool loadText(const td::String& xml, const td::String& untitledName);
    bool isUntitled() const { return _fileName.isEmpty(); }
    bool save(const td::String& fileName);
    bool save() { return save(_fileName); }

    const td::String& getFileName() const { return _fileName; }
    td::String getName() const; //file name without folder and extension
    td::String getFolder() const;
    const td::String& getError() const { return _doc.getError(); }
    bool isModified() const { return _modified; }
    void setModified(bool m = true) { _modified = m; }

    //last power flow result of tfsim (shown on the network)
    PowerFlow& powerFlow() { return _pf; }
    const PowerFlow& powerFlow() const { return _pf; }

    XmlDoc& doc() { return _doc; }
    const XmlDoc& doc() const { return _doc; }
    const std::vector<Element>& elements() const { return _elems; }
    const Element* findElement(const td::String& id) const;
    //index of a source chain as in Figure 1 of the README, docs/images/network_scheme.png (its switch Sn, transformer XFMRn and pi section PIn):
    //left I1 1, G1 2, L1 3; right L2 4, G2 5, I2 6. The fault resistor switch is S7, the arc switch S8.
    static int figureIndex(const Element& source);
    //gives the switches the ids of Figure 1 (initial states and toggles follow); false when nothing changed
    bool renumberSwitches();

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
    bool switchClosed(const td::String& sw, double tMs) const { return tMs < 0 ? initialClosed(sw) : closedAt(sw, tMs); }
    //writes use="true|false"; for a switch it is the element the switch connects (fault: resistor or arc branch)
    bool setInService(const Element& el, bool inService);

    //switches and scenario
    std::vector<td::String> switchIds() const;
    bool initialClosed(const td::String& sw) const;
    void setInitialClosed(const td::String& sw, bool closed);
    bool closedAt(const td::String& sw, double tMs) const;
    const std::vector<Toggle>& toggles() const { return _toggles; }
    void setToggles(const std::vector<Toggle>& toggles);
    td::String tripsText() const;
    bool setTripsText(const td::String& txt, td::String* err = nullptr);
    td::String togglesOf(const td::String& sw) const;        //"20; 80"
    bool setTogglesOf(const td::String& sw, const td::String& times, td::String* err = nullptr);
    //switch of an element that is not in service (use="false"): toggling it has no meaning in tfsim
    bool isSwitchUsable(const td::String& sw) const;
    //message that says how to put the element of a switch in service
    td::String notInServiceMessage(const td::String& sw) const;
    //switches in the toggle list whose element is not in service (empty: all fine)
    std::vector<td::String> unusableToggledSwitches() const;
    //toggles later than the simulation duration (they would never happen)
    std::vector<Toggle> togglesAfterEnd() const;
    td::String afterEndMessage(const Toggle& t) const;

    double lineLength() const;
    double duration() const;
    double faultLocation() const;
    double seriesCompPosition() const;
    td::String faultType() const;
};
