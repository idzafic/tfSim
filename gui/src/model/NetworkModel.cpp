#include "NetworkModel.h"
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cmath>

#include <cstring>
#include <td/MutableString.h>

static bool isFault(const td::String& owner)
{
    return owner.compareConstStr("FAULT");
}

static bool isRight(const td::String& side)
{
    return side.compareConstStr("right");
}

bool NetworkModel::load(const td::String& fileName)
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
    if (renumberSwitches())
        _modified = true;
    return true;
}

bool NetworkModel::loadText(const td::String& xml, const td::String& untitledName)
{
    if (!_doc.setText(xml))
        return false;
    if (_doc.find("TFSim") < 0)
        return false;
    _fileName = td::String();
    _untitledName = untitledName;
    build();
    if (switchOnlyService())
        build();
    renumberSwitches();
    _modified = true;
    return true;
}

bool NetworkModel::save(const td::String& fileName)
{
    if (fileName.isEmpty())
        return false;
    if (!_doc.save(fileName))
        return false;
    _fileName = fileName;
    _modified = false;
    return true;
}

//position of the last '/' or '\\' in the file name, -1 if none
static int lastSlash(const td::String& f)
{
    const char* p = f.c_str();
    int pos = -1;
    for (int i = 0; p[i]; ++i)
        if (p[i] == '/' || p[i] == '\\')
            pos = i;
    return pos;
}

td::String NetworkModel::getName() const
{
    if (_fileName.isEmpty())
        return _untitledName;
    const char* p = _fileName.c_str();
    int b = lastSlash(_fileName) + 1;
    const char* dot = strrchr(p + b, '.');
    size_t len = dot ? (size_t) (dot - (p + b)) : strlen(p + b);
    return td::String(p + b, len);
}

td::String NetworkModel::getFolder() const
{
    int p = lastSlash(_fileName);
    if (p < 0)
        return td::String(".");
    return td::String(_fileName.c_str(), (size_t) p);
}

void NetworkModel::build()
{
    _elems.clear();
    struct Src { const char* tag; Kind kind; int slot; };
    const Src srcs[] = {{"Generator", Kind::Generator, 1}, {"IBR", Kind::IBR, 0}, {"Load", Kind::Load, 2}};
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
                p.id.format("%s%s", e.id.c_str(), suffix);
                p.side = e.side;
                p.owner = e.id;
                p.slot = s.slot;
                _elems.push_back(p);
            };
            part(Kind::Transformer, ".T");
            part(Kind::Pi, ".PI");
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
        e.id.format("SA_%s", e.side.c_str());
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
                e.id.format("%s%s", pre[k], sd);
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
            es.id = _doc.attr(b, "id", k == 0 ? "S7" : "S8");
            es.owner = "FAULT";
            es.slot = k;
            _elems.push_back(es);
        }
    }
    parseTrips();
}

int NetworkModel::figureIndex(const Element& e)
{
    int r = (e.kind == Kind::IBR) ? 0 : (e.kind == Kind::Generator ? 1 : 2);
    return isRight(e.side) ? 6 - r : r + 1;
}

//XML element of a switch: <Switch> of its source, or the Resistor (S7) or Arc (S8) branch of the fault
static int switchXml(const XmlDoc& d, const td::String& owner, Kind ownerKind, int slot)
{
    if (isFault(owner))
        return d.child(d.find("Fault"), slot == 0 ? "Resistor" : "Arc");
    const char* tag = ownerKind == Kind::Generator ? "Generator" : (ownerKind == Kind::IBR ? "IBR" : "Load");
    return d.child(d.findWith(tag, "id", owner.c_str()), "Switch");
}

bool NetworkModel::renumberSwitches()
{
    struct Ren { td::String owner; Kind ownerKind; int slot; td::String from, to; };
    std::vector<Ren> ren;
    std::vector<td::String> after;   //all switch ids after the renumbering
    for (const Element& e : _elems)
    {
        if (e.kind != Kind::Switch)
            continue;
        td::String to;
        Kind ok = Kind::Fault;
        if (isFault(e.owner))
            to = e.slot == 0 ? "S7" : "S8";
        else
        {
            const Element* o = findElement(e.owner);
            if (!o)
                return false;
            ok = o->kind;
            to.format("S%d", figureIndex(*o));
        }
        after.push_back(to);
        if (to != e.id)
            ren.push_back({e.owner, ok, e.slot, e.id, to});
    }
    if (ren.empty())
        return false;
    //two sources of one kind on one side would get the same index: keep the ids of the file
    std::vector<td::String> chk = after;
    std::sort(chk.begin(), chk.end());
    if (std::adjacent_find(chk.begin(), chk.end()) != chk.end())
        return false;
    auto mapId = [&ren](const td::String& id) -> td::String
    {
        for (const Ren& r : ren)
            if (r.from == id)
                return r.to;
        return id;
    };
    //initial states (only those written in the file) and toggles under the old ids
    std::vector<std::pair<td::String, td::String>> states;
    for (const Element& e : _elems)
        if (e.kind == Kind::Switch)
        {
            int sws = _doc.path(_doc.find("Scenario"), "Switches");
            if (sws >= 0 && _doc.hasAttr(sws, e.id.c_str()))
                states.emplace_back(mapId(e.id), _doc.attr(sws, e.id.c_str()));
        }
    std::vector<Toggle> tg = _toggles;
    for (Toggle& t : tg)
        t.sw = mapId(t.sw);
    //new ids (positions in the text move with every edit, so each element is looked up again)
    for (const Ren& r : ren)
        _doc.setAttr(switchXml(_doc, r.owner, r.ownerKind, r.slot), "id", r.to);
    for (const Ren& r : ren)
    {
        int sws = _doc.path(_doc.find("Scenario"), "Switches");
        if (sws >= 0 && _doc.hasAttr(sws, r.from.c_str()))
            _doc.removeAttr(sws, r.from.c_str());
    }
    for (const auto& st : states)
    {
        int sws = _doc.path(_doc.find("Scenario"), "Switches");
        if (sws >= 0)
            _doc.setAttr(sws, st.first.c_str(), st.second);
    }
    build();
    if (!tg.empty())
        setToggles(tg);
    _modified = true;
    return true;
}

const Element* NetworkModel::findElement(const td::String& id) const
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
        case Kind::Pi:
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
        case Kind::Pi: return "Pi";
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
        case Kind::Pi:
        {
            const Element* o = findElement(el.owner);
            if (!o)
                return -1;
            int c = _doc.addChild(xmlOf(*o), partTag(el.kind));
            if (c >= 0 && el.kind == Kind::Pi)
                _doc.setAttr(c, "use", "false");   //a new pi equivalent starts out of service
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
    int cur = el;
    const char* s = relPath;
    while (true)
    {
        const char* e = strchr(s, '/');
        td::String part(s, e ? (size_t) (e - s) : strlen(s));
        int c = _doc.child(cur, part.c_str());
        if (c < 0)
            c = _doc.addChild(cur, part.c_str());
        if (c < 0)
            return -1;
        cur = c;
        if (!e)
            break;
        s = e + 1;
    }
    return cur;
}

static const Element* switchOf(const std::vector<Element>& elems, const td::String& owner);

//Sources and fault branches are switched in and out only by their switches (no "in use" in the GUI). A file with
//use="false" on one of them is converted: the attribute goes, its switch stays open for the whole run and its
//trips are dropped, which is what use="false" meant. Returns true when something changed.
bool NetworkModel::switchOnlyService()
{
    std::vector<td::String> dropTrips;
    bool changed = false;
    for (const Element& e : _elems)
    {
        int x = -1;
        td::String sw;
        if (e.kind == Kind::Generator || e.kind == Kind::IBR || e.kind == Kind::Load)
        {
            x = xmlOf(e);
            if (const Element* s = switchOf(_elems, e.id))
                sw = s->id;
        }
        else if (e.kind == Kind::Switch && isFault(e.owner))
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
        if (!use && !sw.isEmpty())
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
        if (isFault(el.owner))
            return true;   //the branch is switched in and out by its switch
        const Element* o = findElement(el.owner);
        return o ? isInService(*o) : true;
    }
    if (el.kind == Kind::Line || el.kind == Kind::Fault || el.kind == Kind::General || el.kind == Kind::IED
        || el.kind == Kind::CT || el.kind == Kind::VT)
        return true;   //always present (CT and VT use="false" only means an ideal transformer)
    if (el.kind == Kind::Pi)
    {
        //tfsim: a present <Pi> is in use unless use="false"
        const Element* o = findElement(el.owner);
        int x = xmlOf(el);
        return x >= 0 && _doc.attrB(x, "use", true) && (!o || isInService(*o));
    }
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
static const Element* switchOf(const std::vector<Element>& elems, const td::String& owner)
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
        case Kind::Pi:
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
        if (isFault(el.owner))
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

std::vector<td::String> NetworkModel::switchIds() const
{
    std::vector<td::String> ids;
    for (const Element& e : _elems)
        if (e.kind == Kind::Switch)
            ids.push_back(e.id);
    std::sort(ids.begin(), ids.end(), [](const td::String& a, const td::String& b)
    {
        if (a.length() != b.length())
            return a.length() < b.length();
        return a.cCompare(b.c_str()) < 0;
    });
    return ids;
}

bool NetworkModel::initialClosed(const td::String& sw) const
{
    const Element* e = findElement(sw);
    bool def = !(e && isFault(e->owner));
    int sws = _doc.path(_doc.find("Scenario"), "Switches");
    td::String v = _doc.attr(sws, sw.c_str(), "");
    if (v.isEmpty())
        return def;
    return v.compareConstStr("closed") || v.compareConstStr("close") || v.compareConstStr("1") || v.compareConstStr("true") || v.compareConstStr("on");
}

void NetworkModel::setInitialClosed(const td::String& sw, bool closed)
{
    int sc = _doc.find("Scenario");
    if (sc < 0)
        sc = _doc.addChild(root(), "Scenario");
    int sws = ensurePath(sc, "Switches");
    _doc.setAttr(sws, sw.c_str(), closed ? "closed" : "open");
    _modified = true;
}

bool NetworkModel::closedAt(const td::String& sw, double tMs) const
{
    bool st = initialClosed(sw);
    for (const Toggle& t : _toggles)
        if (t.sw == sw && t.tMs <= tMs)
            st = !st;
    return st;
}

static bool parseTogglesText(const td::String& txt, std::vector<Toggle>& out, td::String* err);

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

static bool isSep(char c)
{
    return c == ';' || c == ',' || c == '\n' || c == '\r';
}

//"S7 20; S7 80" or "S7 20 80 120" (several toggles of one switch); separators ; , and new lines
static bool parseTogglesText(const td::String& txt, std::vector<Toggle>& out, td::String* err)
{
    out.clear();
    const char* p = txt.c_str();
    while (*p)
    {
        while (*p && (isSep(*p) || *p == ' ' || *p == '\t'))
            ++p;
        if (!*p)
            break;
        //one part up to the next separator
        const char* e = p;
        while (*e && !isSep(*e))
            ++e;
        td::String part = td::String(p, (size_t) (e - p)).trim();
        const char* q = part.c_str();
        const char* sp = q;
        while (*sp && *sp != ' ' && *sp != '\t')
            ++sp;
        if (!*sp)
        {
            if (err) err->format("Missing time in '%s'", part.c_str());
            return false;
        }
        td::String sw(q, (size_t) (sp - q));
        sw.toUpper();
        const char* r = sp;
        bool any = false;
        while (*r)
        {
            while (*r == ' ' || *r == '\t') ++r;
            if (!*r) break;
            char* end = nullptr;
            double t = strtod(r, &end);
            if (end == r)
            {
                if (err) err->format("Bad time in '%s'", part.c_str());
                return false;
            }
            out.push_back({sw, t});
            any = true;
            r = end;
        }
        if (!any)
        {
            if (err) err->format("Missing time in '%s'", part.c_str());
            return false;
        }
        p = e;
    }
    std::stable_sort(out.begin(), out.end(), [](const Toggle& a, const Toggle& c) { return a.tMs < c.tMs; });
    return true;
}

bool NetworkModel::isSwitchUsable(const td::String& sw) const
{
    const Element* e = findElement(sw);
    return !e || isInService(*e);
}

td::String NetworkModel::notInServiceMessage(const td::String& sw) const
{
    const Element* e = findElement(sw);
    if (!e)
        return td::String();
    td::String what;
    if (isFault(e->owner))
        what = (e->slot == 0) ? "the fault resistor branch (Fault, Resistor)" : "the arc branch (Fault, Arc)";
    else
        what = e->owner;
    td::String msg;
    msg.format("%s belongs to %s, which is not in service. Select it and tick \"In service\" first.", sw.c_str(), what.c_str());
    return msg;
}

td::String NetworkModel::afterEndMessage(const Toggle& t) const
{
    td::String msg;
    msg.format("%s at %g ms is after the end of the simulation (%g ms). Increase \"Duration (ms)\" in the general settings (click on empty space of the network).",
             t.sw.c_str(), t.tMs, duration());
    return msg;
}

std::vector<Toggle> NetworkModel::togglesAfterEnd() const
{
    std::vector<Toggle> v;
    for (const Toggle& t : _toggles)
        if (t.tMs > duration())
            v.push_back(t);
    return v;
}

std::vector<td::String> NetworkModel::unusableToggledSwitches() const
{
    std::vector<td::String> bad;
    for (const Toggle& t : _toggles)
        if (!isSwitchUsable(t.sw) && std::find(bad.begin(), bad.end(), t.sw) == bad.end())
            bad.push_back(t.sw);
    return bad;
}

bool NetworkModel::setTripsText(const td::String& txt, td::String* err)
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

td::String NetworkModel::tripsText() const
{
    td::MutableString s;
    s.reserve(16 * _toggles.size() + 1);
    for (const Toggle& t : _toggles)
    {
        if (s.length() > 0)
            s += "; ";
        s.appendFormat("%s %.10g", t.sw.c_str(), t.tMs);
    }
    return s.getString().clone();
}

void NetworkModel::setToggles(const std::vector<Toggle>& toggles)
{
    _toggles = toggles;
    std::stable_sort(_toggles.begin(), _toggles.end(), [](const Toggle& a, const Toggle& c) { return a.tMs < c.tMs; });
    int sc = _doc.find("Scenario");
    if (sc < 0)
        sc = _doc.addChild(root(), "Scenario");
    int tr = ensurePath(sc, "Trips");
    td::String newTxt = tripsText();
    if (_doc.innerText(tr) != newTxt)
    {
        _doc.setInnerText(tr, newTxt);
        _modified = true;
    }
}

td::String NetworkModel::togglesOf(const td::String& sw) const
{
    td::MutableString s;
    s.reserve(64);
    for (const Toggle& t : _toggles)
    {
        if (t.sw != sw)
            continue;
        if (s.length() > 0)
            s += "; ";
        s.appendFormat("%.10g", t.tMs);
    }
    return s.getString().clone();
}

bool NetworkModel::setTogglesOf(const td::String& sw, const td::String& times, td::String* err)
{
    std::vector<Toggle> mine;
    td::String t = times.trim();
    if (!t.isEmpty() && !isSwitchUsable(sw))
    {
        if (err)
            *err = notInServiceMessage(sw);
        return false;
    }
    if (!t.isEmpty())
    {
        //"20; 80" -> "S4 20 80" (one part with several times)
        td::MutableString m;
        m.reserve(sw.length() + t.length() + 2);
        m += sw;
        m += " ";
        const char* p = t.c_str();
        for (size_t i = 0; p[i]; ++i)
            m.append((p[i] == ';' || p[i] == ',') ? ' ' : p[i]);
        if (!parseTogglesText(m.getString().clone(), mine, err))
            return false;
        for (const Toggle& x : mine)
            if (x.tMs > duration())
            {
                if (err)
                    *err = afterEndMessage(x);
                return false;
            }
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

td::String NetworkModel::faultType() const
{
    return _doc.attr(_doc.find("Fault"), "type", "A-G");
}
