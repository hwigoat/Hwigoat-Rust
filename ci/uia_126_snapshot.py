"""Read-only native UIA snapshot; no browser instrumentation or script injection.
Native UIA exposes the legacy accessible value even where .NET UIA lacks the
LegacyIAccessiblePattern wrapper. Unsupported values stay empty, not inferred.
"""
import json
import sys
from comtypes import COMError
from comtypes.client import CreateObject, GetModule

sys.stdout.reconfigure(encoding='utf-8')
UIA=GetModule('UIAutomationCore.dll')
uia=CreateObject(UIA.CUIAutomation,interface=UIA.IUIAutomation)
types={UIA.UIA_EditControlTypeId:'ControlType.Edit',UIA.UIA_ComboBoxControlTypeId:'ControlType.ComboBox',
       UIA.UIA_DocumentControlTypeId:'ControlType.Document',UIA.UIA_HyperlinkControlTypeId:'ControlType.Hyperlink',
       UIA.UIA_ButtonControlTypeId:'ControlType.Button',UIA.UIA_TextControlTypeId:'ControlType.Text',
       UIA.UIA_TabItemControlTypeId:'ControlType.TabItem',UIA.UIA_SliderControlTypeId:'ControlType.Slider'}
properties=(UIA.UIA_ValueValuePropertyId,UIA.UIA_LegacyIAccessibleValuePropertyId,
            UIA.UIA_RangeValueValuePropertyId,UIA.UIA_SelectionItemIsSelectedPropertyId)
if sys.argv[1]=='--self-test':
    root=uia.GetRootElement()
    assert root.CurrentControlType>0 and UIA.UIA_LegacyIAccessibleValuePropertyId==30093
    print('PASS: native Windows UIA and property access available')
    raise SystemExit(0)

root=uia.ElementFromHandle(int(sys.argv[1]))
found=root.FindAll(UIA.TreeScope_Descendants,uia.CreateTrueCondition())

def property_value(element,identifier,kind,default=None):
    value=element.GetCurrentPropertyValue(identifier)
    return value if isinstance(value,kind) else default

items=[];stale=0
for i in range(found.Length):
    try:
        e=found.GetElement(i)
        if e.CurrentIsOffscreen:continue
        kind=types.get(e.CurrentControlType)
        if kind is None:continue
        b=e.CurrentBoundingRectangle
        if b.right<=b.left or b.bottom<=b.top:continue
        value=property_value(e,UIA.UIA_ValueValuePropertyId,str,'')
        if not value:value=property_value(e,UIA.UIA_LegacyIAccessibleValuePropertyId,str,'')
        items.append(dict(type=kind,name=e.CurrentName or '',value=value,
            range=property_value(e,UIA.UIA_RangeValueValuePropertyId,(int,float)),
            selected=property_value(e,UIA.UIA_SelectionItemIsSelectedPropertyId,bool),
            id=e.CurrentAutomationId or '',enabled=bool(e.CurrentIsEnabled),focused=bool(e.CurrentHasKeyboardFocus),
            x=(b.left+b.right)/2,y=(b.top+b.bottom)/2,width=b.right-b.left,height=b.bottom-b.top))
        if len(items)>=1500:break
    except COMError:
        stale+=1
focus=None
try:
    f=uia.GetFocusedElement()
    focus=dict(name=f.CurrentName or '',type=types.get(f.CurrentControlType,str(f.CurrentControlType)),pid=f.CurrentProcessId)
except COMError:pass
print(json.dumps(dict(title=root.CurrentName,items=items,focus=focus,stale_elements=stale),ensure_ascii=False))
