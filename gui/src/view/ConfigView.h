//
//  TFSimGUI - one tab per network configuration: network canvas and switching timeline on the left,
//  properties on the right (as in TestSplitAndPropEdit).
//
#pragma once
#include <gui/View.h>
#include <gui/SplitterLayout.h>
#include <gui/Alert.h>
#include <functional>
#include "NetworkCanvas.h"
#include "TimelineView.h"
#include "../property/PropertyEditors.h"

class PlainView : public gui::View
{
public:
    PlainView() { setMargins(0, 0, 0, 0); }
};

class ConfigView : public gui::View
{
protected:
    NetworkModel _model;
    gui::SplitterLayout _splitter;      //[left | properties]
    PlainView _leftView;
    gui::SplitterLayout _leftSplitter;  //[network / timeline]
    NetworkCanvas _canvas;
    TimelineView _timeline;
    PropertyEditors _props;
    GeneralProperty _generalProp;
    ElementProperty _elemProp;
    SwitchProperty _switchProp;
    std::function<void()> _onModified;

    void showError(const td::String& err)
    {
        showAlert(gui::tr("inputError"), err);
    }

    td::String _shownElem;
    int _shownPos = -1;

    void modelChanged(bool fromProps)
    {
        if (_model.powerFlow().valid)
            _model.powerFlow().stale = true;
        _canvas.reDraw();
        _timeline.refresh();
        if (!fromProps)
            _props.updateValues();
        if (_onModified)
            _onModified();
    }

    void showProperties(const Element* e)
    {
        if (!e)
        {
            _generalProp.bindRoot(&_model);
            _props.setCurrentEditor((int) Kind::General, &_generalProp, true);
            return;
        }
        if (e->kind == Kind::Switch)
        {
            _switchProp.bind(&_model, *e);
            _props.setCurrentEditor((int) Kind::Switch, &_switchProp, true);
            return;
        }
        size_t n = 0;
        int pos = (int) e->kind;
        const Field* f = PropertyEditors::fieldsOf(e->kind, n);
        if (e->kind == Kind::Exciter || e->kind == Kind::PSS || e->kind == Kind::Governor)
        {
            //one editor per controller type
            int idx = 0;
            f = ElementProperty::ctlFields(e->kind, _model.doc().attr(_model.xmlOf(*e), "type", ""), n, &idx);
            pos = PropertyEditors::editorPos(e->kind, idx);
        }
        _shownElem = e->id;
        _shownPos = pos;
        _elemProp.bind(&_model, *e, f, n);
        _props.setCurrentEditor(pos, &_elemProp, true);
    }

    //after a controller type change: switch to the editor of the new type
    void reShowIfTypeChanged()
    {
        const Element* e = _model.findElement(_shownElem);
        if (!e || (e->kind != Kind::Exciter && e->kind != Kind::PSS && e->kind != Kind::Governor))
            return;
        size_t n = 0;
        int idx = 0;
        ElementProperty::ctlFields(e->kind, _model.doc().attr(_model.xmlOf(*e), "type", ""), n, &idx);
        if (PropertyEditors::editorPos(e->kind, idx) != _shownPos)
            showProperties(e);
    }

public:
    ConfigView()
    : _splitter(gui::SplitterLayout::Orientation::Horizontal, gui::SplitterLayout::AuxiliaryCell::Second)
    , _leftSplitter(gui::SplitterLayout::Orientation::Vertical, gui::SplitterLayout::AuxiliaryCell::Second)
    {
        setMargins(0, 0, 0, 0);
        _leftSplitter.setContent(_canvas, _timeline);
        _leftView.setLayout(&_leftSplitter);
        _splitter.setToolTipForMinimizedAux(gui::tr("Properties"));
        _splitter.setContent(_leftView, _props);
        setLayout(&_splitter);

        auto onPropChange = [this]() { modelChanged(true); };
        _generalProp.onChanged(onPropChange);
        _elemProp.onChanged([this]() { modelChanged(true); reShowIfTypeChanged(); });
        _switchProp.onChanged([this]() { modelChanged(true); _props.updateValues(); });
        _generalProp.onError([this](const td::String& e) { showError(e); });
        _switchProp.onError([this](const td::String& e) { showError(e); });
        _timeline.onError([this](const td::String& e) { showError(e); });

        _canvas.onSelect([this](const Element* e) { showProperties(e); });
        _canvas.onModelChanged([this]() { modelChanged(false); });
        _timeline.onChanged([this]() { modelChanged(false); });
        //the network shows the switch states at the time chosen on the timeline
        _timeline.onViewTime([this](double t) { _canvas.setViewTime(t); });
        _timeline.onSwitchPicked([this](const td::String& sw)
        {
            const Element* e = _model.findElement(sw);
            if (!e)
                return;
            _canvas.select(sw);
            showProperties(e);
        });
    }

    bool load(const td::String& fileName, td::String& err)
    {
        if (!_model.load(fileName))
        {
            err = _model.getError().isEmpty() ? td::String("Not a tfsim network file (no <TFSim> element)") : _model.getError();
            return false;
        }
        _canvas.setModel(&_model);
        _canvas.setViewTime(0);
        _timeline.setModel(&_model);
        showProperties(nullptr);
        return true;
    }

    //new network from XML text (no file until it is saved)
    bool loadNew(const td::String& xml, const td::String& name, td::String& err)
    {
        if (!_model.loadText(xml, name))
        {
            err = _model.getError().isEmpty() ? td::String("Default network is not a tfsim network") : _model.getError();
            return false;
        }
        _canvas.setModel(&_model);
        _timeline.setModel(&_model);
        showProperties(nullptr);
        return true;
    }

    NetworkModel& getModel() { return _model; }

    void setPowerFlow(const PowerFlow& pf)
    {
        _model.powerFlow() = pf;
        _canvas.reDraw();
    }

    void onModified(const std::function<void()>& fn) { _onModified = fn; }

    void reloadValues()
    {
        _props.updateValues();
        _canvas.reDraw();
        _timeline.refresh();
    }
};
