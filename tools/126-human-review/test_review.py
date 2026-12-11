"""Unit checks of the evidence validator; never access a browser or a website."""
import copy
import unittest
import review

URL='https://www.youtube.com/watch?v=first_ID&list=Mix%2F1&t=17&dup=1&dup=2#chapter'
def sample(value=URL):
    return {'items':[
        dict(type='ControlType.ComboBox',name=review.ADDRESS,value=value,enabled=True,focused=False,y=80),
        dict(type='ControlType.TabItem',name='Video',value='',selected=True,y=30),
        dict(type='ControlType.Document',name='Video',value=value)],'focus':{'name':'Video'}}

class Validation(unittest.TestCase):
    def test_full_url_untouched(self):
        self.assertEqual(review.pre_click(sample())['displayed_before_click'],URL)
    def test_origin_is_not_watch(self):
        with self.assertRaises(ValueError):review.pre_click(sample('https://www.youtube.com/'))
    def test_document_mismatch_rejected(self):
        d=sample();d['items'][2]['value']=URL+'&extra=1'
        with self.assertRaises(ValueError):review.pre_click(d)
    def test_no_document_fallback(self):
        d=sample();d['items'].pop()
        with self.assertRaises(ValueError):review.pre_click(d)
    def test_editing_rejected(self):
        d=sample();d['items'][0]['focused']=True
        with self.assertRaises(ValueError):review.pre_click(d)
    def test_multiple_tabs_rejected(self):
        d=sample();d['items'].append(copy.deepcopy(d['items'][1]))
        with self.assertRaises(ValueError):review.pre_click(d)
    def test_restriction_is_blocked(self):
        d=sample();d['items'].append(dict(name='Sign in to confirm you\u2019re not a bot'))
        with self.assertRaises(review.Blocked):review.pre_click(d)
    def test_exact_target_under_pointer(self):
        d=sample();target='https://www.youtube.com/watch?v=second_ID&feature=related'
        d['items'].append(dict(name='Recommendation',value=target,type='ControlType.Hyperlink',enabled=True,x=800,y=300,width=200,height=80))
        self.assertEqual(review.recommendation(d,800,300,'first_ID'),target)
        with self.assertRaises(ValueError):review.recommendation(d,100,100,'first_ID')
    def test_duplicate_video_id_rejected(self):
        self.assertIsNone(review.watch_id(URL.split('#')[0]+'&v=second_ID'))

if __name__=='__main__':unittest.main()
