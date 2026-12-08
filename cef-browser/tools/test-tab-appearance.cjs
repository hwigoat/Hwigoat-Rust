const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../../browser/src/ui.html'), 'utf8');
const start = source.indexOf('function tabAppearance(');
const end = source.indexOf('function structuralTabs(', start);
assert.ok(start >= 0 && end > start);
const context = vm.createContext({icon: name => ({name})});
vm.runInContext(source.slice(start, end), context);

test('1.2.5 tab glyph priority, with no invented CEF low-memory state', () => {
  for (const [tab, expected] of [
    [{url:'about:blank'}, 'tab_new'],
    [{url:'https://www.google.com/', title:'새 탭'}, 'tab_new'],
    [{url:'https://www.google.com/', title:'Google'}, 'globe'],
    [{url:'http://fixture.test/', private:true, sleep:true}, 'private'],
    [{url:'http://fixture.test/', sleep:true}, 'sleep'],
    [{url:'http://fixture.test/', low:true}, 'insecure'],
    [{url:'https://fixture.test/'}, 'globe'],
    [{url:'https://fixture.test/', low:true}, 'tab_low'],
  ]) assert.equal(context.tabAppearance(tab).mode, expected);
});

test('tab metadata updates replace only the status glyph, and label HTTP', () => {
  const replacements = [];
  const attributes = {};
  const label = {
    dataset: {},
    firstElementChild: {replaceWith: icon => replacements.push(icon.name)},
    setAttribute: (key, value) => { attributes[key] = value; },
  };
  const tab = {title:'Fixture', url:'http://fixture.test/'};
  context.describeTab(label, tab);
  context.describeTab(label, {...tab, muted:true, playing:true});
  assert.deepEqual(replacements, ['warning']);
  assert.match(label.title, /암호화되지 않음/);
  assert.match(attributes['aria-label'], /^Fixture .*암호화되지 않음/);
});
