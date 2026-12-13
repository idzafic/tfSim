#include "NetworkModel.h"
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cmath>

static std::string trim(const std::string& s)
{
    size_t b = s.find_first_not_of(" \t\r\n");
    if (b == std::string::npos)
        return "";
    size_t e = s.find_last_not_of(" \t\r\n");
    return s.substr(b, e - b + 1);
}

static std::string fmtNum(double v)
{
    char buf[48];
    snprintf(buf, sizeof(buf), "%.10g", v);
    return buf;
}

bool NetworkModel::load(const std::string& fileName)
{
    if (!_doc.load(fileName))
        return false;
    if (_doc.find("TFSim") < 0)
        return false;
    _fileName = fileName;
    build();
    _modified = false;
    if (switchOnlyService())
    {
        build();
        _modified = true;
    }
    return true;
}

bool NetworkModel::loadText(const std::string& xml, const std::string& untitledName)
{
    if (!_doc.setText(xml))
        return false;
    if (_doc.find("TFSim") < 0)
        return false;
    _fileName.clear();
    _untitledName = untitledName;
    build();
    if (switchOnlyService())
        build();
    _modified = true;
    return true;
}

bool NetworkModel::save(const std::string& fileName)
{
    if (fileName.empty())
        return false;
    if (!_doc.save(fileName))
        return false;
    _fileName = fileName;
    _modified = false;
    return true;
}

std::string NetworkModel::getName() const
{
    if (_fileName.empty())
        return _untitledName;
    std::string n = _fileName;
    size_t p = n.find_last_of("/\\");
    if (p != std::string::npos)
        n = n.substr(p + 1);
    p = n.rfind('.');
    if (p != std::string::npos)
        n = n.substr(0, p);
    return n;
}

std::string NetworkModel::getFolder() const
{
    size_t p = _fileName.find_last_of("/\\");
    if (p == std::string::npos)
        return ".";
    return _fileName.substr(0, p);
}

void NetworkModel::build()
{
    _elems.clear();
    struct Src { const char* tag; Kind kind; int slot; };
    const Src srcs[] = {{"Generator", Kind::Generator, 0}, {"IBR", Kind::IBR, 1}, {"Load", Kind::Load, 2}};
    for (const Src& s : srcs)
    {
        for (int x = _doc.find(s.tag); x >= 0; x = _doc.find(s.tag, x))
        {
            Element e;
            e.kind = s.kind;
            e.id = _doc.attr(x, "id");
            e.side = _doc.attr(x, "side", "left");
            e.slot = s.slot;
            _elems.push_back(e);
            //parts of the chain that are configured on their own
            auto part = [&](Kind k, const char* suffix)
            {
                Element p;
                p.kind = k;
                p.id = e.id + suffix;
                p.side = e.side;
                p.owner = e.id;
                p.slot = s.slot;
                _elems.push_back(p);
            };
            part(Kind::Transformer, ".T");
            if (s.kind == Kind::IBR)
                part(Kind::DCSource, ".DC");
            if (s.kind == Kind::Generator)
            {
                part(Kind::Exciter, ".AVR");
                part(Kind::PSS, ".PSS");
                part(Kind::Governor, ".GOV");
            }
            int sw = _doc.child(x, "Switch");
            if (sw >= 0)
            {
                Element es;
                es.kind = Kind::Switch;
                es.id = _doc.attr(sw, "id");
                es.side = e.side;
                es.owner = e.id;
                es.slot = s.slot;
                _elems.push_back(es);
            }
        }
    }
    if (_doc.find("Line") >= 0)
    {
        Element e;
        e.kind = Kind::Line;
        e.id = _doc.attr(_doc.find("Line"), "id", "LINE");
        _elems.push_back(e);
    }
    int sc = _doc.find("SeriesCompensation");
    if (sc >= 0)
    {
        Element e;
        e.kind = Kind::SeriesComp;
        e.id = "SC";
        _elems.push_back(e);
    }
    for (int x = _doc.find("SurgeArrester"); x >= 0; x = _doc.find("SurgeArrester", x))
    {
        Element e;
        e.kind = Kind::Arrester;
        e.side = _doc.attr(x, "side", "left");
        e.id = "SA_" + e.side;
        _elems.push_back(e);
    }
    //measurement chain at both line terminals: CT, VT and IED are always shown; their XML elements are
    //created when a property is first changed (missing elements mean an ideal CT and VT)
    if (_doc.find("Line") >= 0)
    {
        const char* sides[] = {"left", "right"};
        const Kind kinds[] = {Kind::IED, Kind::CT, Kind::VT};
        const char* pre[] = {"IED_", "CT_", "VT_"};
        for (int k = 0; k < 3; ++k)
            for (const char* sd : sides)
            {
                Element e;
                e.kind = kinds[k];
                e.side = sd;
                e.id = std::string(pre[k]) + sd;
                _elems.push_back(e);
            }
    }
    int f = _doc.find("Fault");
    if (f >= 0)
    {
        Element e;
        e.kind = Kind::Fault;
        e.id = "FAULT";
        _elems.push_back(e);
        const char* br[] = {"Resistor", "Arc"};
        for (int k = 0; k < 2; ++k)
        {
            int b = _doc.child(f, br[k]);
            if (b < 0)
                continue;
            Element es;
            es.kind = Kind::Switch;
            es.id = _doc.attr(b, "id", k == 0 ? "S4" : "S5");
            es.owner = "FAULT";
            es.slot = k;
            _elems.push_back(es);
        }
    }
    parseTrips();
}

const Element* NetworkModel::findElement(const std::string& id) const
{
    for (const Element& e : _elems)
        if (e.id == id)
            return &e;
    return nullptr;
}

int NetworkModel::xmlOf(const Element& el) const
{
    switch (el.kind)
    {
        case Kind::General: return root();
        case Kind::Generator: return _doc.findWith("Generator", "id", el.id.c_str());
        case Kind::IBR: return _doc.findWith("IBR", "id", el.id.c_str());
        case Kind::Load: return _doc.findWith("Load", "id", el.id.c_str());
        case Kind::Line: return _doc.find("Line");
        case Kind::Fault: return _doc.find("Fault");
        case Kind::SeriesComp: return _doc.find("SeriesCompensation");
        case Kind::Arrester: return _doc.findWith("SurgeArrester", "side", el.side.c_str());
        case Kind::IED: return _doc.findWith("Acquisition", "side", el.side.c_str());   //own block of this terminal
        case Kind::Transformer:
        case Kind::DCSource:
        case Kind::Exciter:
        case Kind::PSS:
        case Kind::Governor:
        {
            const Element* o = findElement(el.owner);
            return o ? _doc.child(xmlOf(*o), partTag(el.kind)) : -1;
        }
        case Kind::CT:
        case Kind::VT:
        {
            const char* tag = (el.kind == Kind::CT) ? "CurrentTransformer" : "VoltageTransformer";
            int x = _doc.findWith(tag, "side", el.side.c_str());
            return x >= 0 ? x : _doc.findWith(tag, "terminal", el.side.c_str());
        }
        default: return -1;
    }
}

const char* NetworkModel::partTag(Kind k)
{
    switch (k)
    {
        case Kind::Transformer: return "Transformer";
        case Kind::DCSource: return "DC";
        case Kind::Exciter: return "Exciter";
        case Kind::PSS: return "PSS";
        case Kind::Governor: return "Governor";
        default: return "";
    }
}

int NetworkModel::ensureXmlOf(const Element& el)
{
    int x = xmlOf(el);
    if (x >= 0)
        return x;
    switch (el.kind)
    {
        case Kind::Transformer:
        case Kind::DCSource:
        case Kind::Exciter:
        case Kind::PSS:
        case Kind::Governor:
        {
            const Element* o = findElement(el.owner);
            if (!o)
                return -1;
            int c = _doc.addChild(xmlOf(*o), partTag(el.kind));
            if (c >= 0 && (el.kind == Kind::Exciter || el.kind == Kind::PSS || el.kind == Kind::Governor))
            {
                //a new controller starts out of service with the first type of its list
                _doc.setAttr(c, "use", "false");
                _doc.setAttr(c, "type", el.kind == Kind::Exciter ? "SEXS" : (el.kind == Kind::PSS ? "PSS1A" : "TGOV1"));
            }
            return xmlOf(el);
        }
        case Kind::IED:
        {
            //own acquisition block of this terminal; omitted attributes fall back to the shared block
            int a = _doc.addChild(root(), "Acquisition");
            if (a >= 0)
            {
                _doc.setAttr(a, "side", el.side);
                _doc.setAttr(a, "use", "true");
            }
            return xmlOf(el);
        }
        case Kind::CT:
        case Kind::VT:
        {
            int dev = ensurePath(root(), "Devices");
            if (dev < 0)
                return -1;
            x = _doc.addChild(dev, el.kind == Kind::CT ? "CurrentTransformer" : "VoltageTransformer");
            if (x >= 0)
            {
                _doc.setAttr(x, "side", el.side);
                _doc.setAttr(x, "use", "false");
            }
            return xmlOf(el);
        }
        default:
            return x;
    }
}

int NetworkModel::ensurePath(int el, const char* relPath)
{
    if (el < 0 || !relPath || !*relPath)
        return el;
    std::string p(relPath);
    int cur = el;
    size_t s = 0;
    while (true)
    {
        size_t e = p.find('/', s);
        std::string part = p.substr(s, e == std::string::npos ? std::string::npos : e - s);
        int c = _doc.child(cur, part.c_str());
        if (c < 0)
            c = _doc.addChild(cur, part.c_str());
        if (c < 0)
            return -1;
        cur = c;
        if (e == std::string::npos)
            break;
        s = e + 1;
    }
    return cur;
}

static const Element* switchOf(const std::vector<Element>& elems, const std::string& owner);

//Sources and fault branches are switched in and out only by their switches (no "in use" in the GUI). A file with
//use="false" on one of them is converted: the attribute goes, its switch stays open for the whole run and its
//trips are dropped, which is what use="false" meant. Returns true when something changed.
bool NetworkModel::switchOnlyService()
{
    std::vector<std::string> dropTrips;
    bool changed = false;
    for (const Element& e : _elems)
    {
        int x = -1;
        std::string sw;
        if (e.kind == Kind::Generator || e.kind == Kind::IBR || e.kind == Kind::Load)
        {
            x = xmlOf(e);
            if (const Element* s = switchOf(_elems, e.id))
                sw = s->id;
        }
        else if (e.kind == Kind::Switch && e.owner == "FAULT")
        {
            x = _doc.child(_doc.find("Fault"), e.slot == 0 ? "Resistor" : "Arc");
            sw = e.id;
        }
        else
            continue;
        if (x < 0 || !_doc.hasAttr(x, "use"))
            continue;
        bool use = _doc.attrB(x, "use", true);
        _doc.removeAttr(x, "use");
        changed = true;
        if (!use && !sw.empty())
        {
            setInitialClosed(sw, false);
            dropTrips.push_back(sw);
        }
    }
    if (!dropTrips.empty())
    {
        std::vector<Toggle> keep;
        for (const Toggle& t : _toggles)
            if (std::find(dropTrips.begin(), dropTrips.end(), t.sw) == dropTrips.end())
                keep.push_back(t);
        if (keep.size() != _toggles.size())
            setToggles(keep);
    }
    return changed;
}

bool NetworkModel::isInService(const Element& el) const
{
    if (el.kind == Kind::Switch)
    {
        if (el.owner == "FAULT")
            return true;   //the branch is switched in and out by its switch
        const Element* o = findElement(el.owner);
        return o ? isInService(*o) : true;
    }
    if (el.kind == Kind::Line || el.kind == Kind::Fault || el.kind == Kind::General || el.kind == Kind::IED
        || el.kind == Kind::CT || el.kind == Kind::VT)
        return true;   //always present (CT and VT use="false" only means an ideal transformer)
    if (el.kind == Kind::Transformer || el.kind == Kind::DCSource)
    {
        const Element* o = findElement(el.owner);
        return o ? isInService(*o) : true;
    }
    if (el.kind == Kind::Generator || el.kind == Kind::IBR || el.kind == Kind::Load)
        return true;   //switched in and out by its switch only
    if (el.kind == Kind::Exciter || el.kind == Kind::PSS || el.kind == Kind::Governor)
        return _doc.attrB(xmlOf(el), "use", true) && xmlOf(el) >= 0;   //tfsim: a present element is in use unless use="false"
    return _doc.attrB(xmlOf(el), "use", el.kind != Kind::SeriesComp && el.kind != Kind::Arrester);
}

//switch of an element (G1 -> S2), nullptr if none
static const Element* switchOf(const std::vector<Element>& elems, const std::string& owner)
{
    for (const Element& s : elems)
        if (s.kind == Kind::Switch && s.owner == owner)
            return &s;
    return nullptr;
}

bool NetworkModel::networkEnergized(double tMs) const
{
    for (const Element& e : _elems)
    {
        if (e.kind != Kind::Generator && e.kind != Kind::IBR)
            continue;
        const Element* s = switchOf(_elems, e.id);
        if (isInService(e) && (!s || switchClosed(s->id, tMs)))
            return true;
    }
    return false;
}

bool NetworkModel::isEnergized(const Element& el, double tMs) const
{
    if (!networkEnergized(tMs))
        return false;
    switch (el.kind)
    {
        case Kind::Line:
        case Kind::Fault:
        case Kind::General:
            return true;
        case Kind::Switch:
            //the group behind the switch (fault branch, or the chain of a source or load)
            return isInService(el) && switchClosed(el.id, tMs);
        case Kind::Transformer:
        case Kind::DCSource:
        case Kind::Exciter:
        case Kind::PSS:
        case Kind::Governor:
        {
            const Element* o = findElement(el.owner);   //energized with its source
            return o && isEnergized(*o, tMs) && isInService(el);
        }
        case Kind::Generator:
        case Kind::IBR:
        case Kind::Load:
        {
            const Element* s = switchOf(_elems, el.id);
            return isInService(el) && (!s || switchClosed(s->id, tMs));
        }
        default:
            return isInService(el);
    }
}

bool NetworkModel::setInService(const Element& el, bool inService)
{
    if (isInService(el) == inService)
        return false;
    int x = -1;
    if (el.kind == Kind::Switch)
    {
        if (el.owner == "FAULT")
            x = _doc.child(_doc.find("Fault"), el.slot == 0 ? "Resistor" : "Arc");
        else if (const Element* o = findElement(el.owner))
            return setInService(*o, inService);
    }
    else if (el.kind != Kind::Line && el.kind != Kind::Fault && el.kind != Kind::General)
        x = xmlOf(el);
    if (x < 0)
        return false;
    _doc.setAttr(x, "use", inService ? "true" : "false");
    _modified = true;
    return true;
}

std::vector<std::string> NetworkModel::switchIds() const
{
    std::vector<std::string> ids;
    for (const Element& e : _elems)
        if (e.kind == Kind::Switch)
            ids.push_back(e.id);
    std::sort(ids.begin(), ids.end(), [](const std::string& a, const std::string& b)
    {
        if (a.size() != b.size())
            return a.size() < b.size();
        return a < b;
    });
    return ids;
}

bool NetworkModel::initialClosed(const std::string& sw) const
{
    const Element* e = findElement(sw);
    bool def = !(e && e->owner == "FAULT");
    int sws = _doc.path(_doc.find("Scenario"), "Switches");
    std::string v = _doc.attr(sws, sw.c_str(), "");
    if (v.empty())
        return def;
    return v == "closed" || v == "close" || v == "1" || v == "true" || v == "on";
}

void NetworkModel::setInitialClosed(const std::string& sw, bool closed)
{
    int sc = _doc.find("Scenario");
    if (sc < 0)
        sc = _doc.addChild(root(), "Scenario");
    int sws = ensurePath(sc, "Switches");
    _doc.setAttr(sws, sw.c_str(), closed ? "closed" : "open");
    _modified = true;
}

bool NetworkModel::closedAt(const std::string& sw, double tMs) const
{
    bool st = initialClosed(sw);
    for (const Toggle& t : _toggles)
        if (t.sw == sw && t.tMs <= tMs)
            st = !st;
    return st;
}

static bool parseTogglesText(const std::string& txt, std::vector<Toggle>& out, std::string* err);

//toggles as they are in the file (also on switches that are not in service, Solve reports those)
void NetworkModel::parseTrips()
{
    _toggles.clear();
    int tr = _doc.path(_doc.find("Scenario"), "Trips");
    std::vector<Toggle> t;
    if (parseTogglesText(_doc.innerText(tr), t, nullptr))
    {
        _toggles = t;
        std::stable_sort(_toggles.begin(), _toggles.end(), [](const Toggle& x, const Toggle& y) { return x.tMs < y.tMs; });
    }
    _modified = false;
}

static bool parseTogglesText(const std::string& txt, std::vector<Toggle>& out, std::string* err)
{
    out.clear();
    std::string s = txt;
    for (char& c : s)
        if (c == '\n' || c == '\r' || c == ',')
            c = ';';
    size_t b = 0;
    while (b <= s.size())
    {
        size_t e = s.find(';', b);
        std::string part = trim(s.substr(b, e == std::string::npos ? std::string::npos : e - b));
        if (!part.empty())
        {
            //"S4 20" or "S4 20 80 120" (several toggles of one switch)
            size_t sp = part.find_first_of(" \t");
            if (sp == std::string::npos)
            {
                if (err) *err = "Missing time in '" + part + "'";
                return false;
            }
            std::string sw = part.substr(0, sp);
            for (char& c : sw) c = (char) toupper((unsigned char) c);
            std::string rest = part.substr(sp);
            const char* p = rest.c_str();
            bool any = false;
            while (*p)
            {
                while (*p == ' ' || *p == '\t') ++p;
                if (!*p) break;
                char* end = nullptr;
                double t = strtod(p, &end);
                if (end == p)
                {
                    if (err) *err = "Bad time in '" + part + "'";
                    return false;
                }
                out.push_back({sw, t});
                any = true;
                p = end;
            }
            if (!any)
            {
                if (err) *err = "Missing time in '" + part + "'";
                return false;
            }
        }
        if (e == std::string::npos)
            break;
        b = e + 1;
    }
    std::stable_sort(out.begin(), out.end(), [](const Toggle& a, const Toggle& c) { return a.tMs < c.tMs; });
    return true;
}

bool NetworkModel::isSwitchUsable(const std::string& sw) const
{
    const Element* e = findElement(sw);
    return !e || isInService(*e);
}

std::string NetworkModel::notInServiceMessage(const std::string& sw) const
{
    const Element* e = findElement(sw);
    if (!e)
        return "";
    std::string what;
    if (e->owner == "FAULT")
        what = (e->slot == 0) ? "the fault resistor branch (Fault, Resistor)" : "the arc branch (Fault, Arc)";
    else
        what = e->owner;
    return sw + " belongs to " + what + ", which is not in service. Select it and tick \"In service\" first.";
}

std::string NetworkModel::afterEndMessage(const Toggle& t) const
{
    char buf[256];
    snprintf(buf, sizeof(buf), "%s at %g ms is after the end of the simulation (%g ms). Increase \"Duration (ms)\" in the general settings (click on empty space of the network).",
             t.sw.c_str(), t.tMs, duration());
    return buf;
}

std::vector<Toggle> NetworkModel::togglesAfterEnd() const
{
    std::vector<Toggle> v;
    for (const Toggle& t : _toggles)
        if (t.tMs > duration())
            v.push_back(t);
    return v;
}

std::vector<std::string> NetworkModel::unusableToggledSwitches() const
{
    std::vector<std::string> bad;
    for (const Toggle& t : _toggles)
        if (!isSwitchUsable(t.sw) && std::find(bad.begin(), bad.end(), t.sw) == bad.end())
            bad.push_back(t.sw);
    return bad;
}

bool NetworkModel::setTripsText(const std::string& txt, std::string* err)
{
    std::vector<Toggle> t;
    if (!parseTogglesText(txt, t, err))
        return false;
    for (const Toggle& x : t)
    {
        if (x.tMs > duration())
        {
            if (err)
                *err = afterEndMessage(x);
            return false;
        }
        if (!isSwitchUsable(x.sw))
        {
            if (err)
                *err = notInServiceMessage(x.sw);
            return false;
        }
    }
    setToggles(t);
    return true;
}

std::string NetworkModel::tripsText() const
{
    std::string s;
    for (const Toggle& t : _toggles)
    {
        if (!s.empty())
            s += "; ";
        s += t.sw + " " + fmtNum(t.tMs);
    }
    return s;
}

void NetworkModel::setToggles(const std::vector<Toggle>& toggles)
{
    _toggles = toggles;
    std::stable_sort(_toggles.begin(), _toggles.end(), [](const Toggle& a, const Toggle& c) { return a.tMs < c.tMs; });
    int sc = _doc.find("Scenario");
    if (sc < 0)
        sc = _doc.addChild(root(), "Scenario");
    int tr = ensurePath(sc, "Trips");
    std::string newTxt = tripsText();
    if (_doc.innerText(tr) != newTxt)
    {
        _doc.setInnerText(tr, newTxt);
        _modified = true;
    }
}

std::string NetworkModel::togglesOf(const std::string& sw) const
{
    std::string s;
    for (const Toggle& t : _toggles)
    {
        if (t.sw != sw)
            continue;
        if (!s.empty())
            s += "; ";
        s += fmtNum(t.tMs);
    }
    return s;
}

bool NetworkModel::setTogglesOf(const std::string& sw, const std::string& times, std::string* err)
{
    std::vector<Toggle> mine;
    std::string t = trim(times);
    if (!t.empty() && !isSwitchUsable(sw))
    {
        if (err)
            *err = notInServiceMessage(sw);
        return false;
    }
    if (!t.empty())
    {
        std::string s = t;
        for (char& c : s)
            if (c == ';' || c == ',')
                c = ' ';
        std::vector<Toggle> chk;
        if (parseTogglesText(sw + " " + s, chk, err))
            for (const Toggle& x : chk)
                if (x.tMs > duration())
                {
                    if (err)
                        *err = afterEndMessage(x);
                    return false;
                }
        s = t;
        for (char& c : s)
            if (c == ';' || c == ',')
                c = ' ';
        if (!parseTogglesText(sw + " " + s, mine, err))
            return false;
    }
    std::vector<Toggle> all;
    for (const Toggle& x : _toggles)
        if (x.sw != sw)
            all.push_back(x);
    all.insert(all.end(), mine.begin(), mine.end());
    setToggles(all);
    return true;
}

double NetworkModel::lineLength() const
{
    return _doc.attrD(_doc.find("Line"), "length_km", 200);
}

double NetworkModel::duration() const
{
    return _doc.attrD(_doc.find("Simulation"), "duration_ms", 200);
}

double NetworkModel::faultLocation() const
{
    return _doc.attrD(_doc.find("Fault"), "location_km", lineLength() / 2);
}

double NetworkModel::seriesCompPosition() const
{
    return _doc.attrD(_doc.find("SeriesCompensation"), "position_km", lineLength() / 2);
}

std::string NetworkModel::faultType() const
{
    return _doc.attr(_doc.find("Fault"), "type", "A-G");
}
