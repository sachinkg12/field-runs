from collections import Counter,defaultdict
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
import json
from pathlib import Path
import unittest
from app.applications import SUMMARY_CODE
from credential_smoke import CATALOG,anthropic_usage
from controlled_study import (POLICIES,Cell,ControlledTransport,complete_cache_schedule,
    chained_read_program,proposed_cells,summary_code_description)
from native_budget import usage_for,charge,reservation_input_rate


class ClaudeWorkflowCacheTests(unittest.TestCase):
    def test_saved_provider_usage_and_charge_remain_compatible(self):
        folder=Path(__file__).resolve().parents[1]/'results/native-python-pilot-20261211/summary/claude-ordinary/native-requests/001'
        response=json.loads((folder/'response.json').read_text())
        receipt=json.loads((folder/'receipt.json').read_text())
        self.assertIn('output_tokens_details',response['usage'])
        p=CATALOG['claude']
        self.assertEqual(charge(p,usage_for(p,response),2048),Decimal(receipt['estimated_usd']))

    def test_thinking_breakdown_is_inclusive_and_never_charged_twice(self):
        response=self.response();p=CATALOG['claude']
        original=charge(p,usage_for(p,response),2048)
        response['usage']['output_tokens_details']={'thinking_tokens':7}
        self.assertEqual(charge(p,usage_for(p,response),2048),original)
        for bad in [{'thinking_tokens':18},{'other_category':0},None]:
            response['usage']['output_tokens_details']=bad
            with self.assertRaises(ValueError):usage_for(p,response)

    def response(self):
        # A prepared schema case, not a model measurement. Distinct counts expose
        # errors that subtract Claude's disjoint cache fields from normal input.
        return {'usage':{'input_tokens':101,'output_tokens':17,'cache_read_input_tokens':1003,
            'cache_creation_input_tokens':701,
            'cache_creation':{'ephemeral_5m_input_tokens':307,'ephemeral_1h_input_tokens':394}}}

    def test_disjoint_counts_and_both_write_lifetimes_are_priced_once(self):
        response=self.response();saved=deepcopy(response)
        p=CATALOG['claude'];usage=usage_for(p,response)
        self.assertEqual(usage,{'input':1805,'output':17,'cached':1003,'write_5m':307,'write_1h':394})
        expected=(Decimal(101)*2+Decimal(1003)*Decimal('.1')+Decimal(307)*Decimal('2.5')+Decimal(394)*4+Decimal(17)*10)/1000000
        self.assertEqual(charge(p,usage,2048),expected)
        self.assertEqual(reservation_input_rate(p),Decimal('4'))
        self.assertEqual(response,saved)

    def test_zero_cache_schema_keeps_original_normalized_shape(self):
        self.assertEqual(usage_for(CATALOG['claude'],{'usage':{'input_tokens':101,'output_tokens':17}}),
                         {'input':101,'output':17,'cached':0})

    def test_incomplete_or_unknown_write_lifetime_stops_accounting(self):
        for bad in [{},None,{'ephemeral_5m_input_tokens':1},{'ephemeral_2h_input_tokens':701}]:
            r=self.response();r['usage']['cache_creation']=bad
            with self.assertRaises(ValueError):usage_for(CATALOG['claude'],r)

    def test_unknown_usage_and_price_modifiers_fail_closed(self):
        for field,value in [('new_billable_category',0),('speed','fast'),('service_tier','priority'),
                            ('server_tool_use',{'web_search_requests':1})]:
            r=self.response();r['usage'][field]=value
            with self.assertRaises(ValueError):usage_for(CATALOG['claude'],r)

    def test_tiny_credential_parser_still_rejects_cache_usage(self):
        with self.assertRaises(ValueError):anthropic_usage(self.response())


class ControlledPolicyTests(unittest.TestCase):
    def test_a_different_model_cannot_inherit_sonnet_cache_prices(self):
        other=replace(CATALOG['claude'],model='unconfigured-claude-model')
        with self.assertRaises(ValueError):
            ControlledTransport(other,POLICIES['claude-automatic-5m'],'one',object())
        with self.assertRaises(ValueError):
            charge(other,{'input':10,'output':1,'cached':0,'write_5m':10},2048)

    def test_openai_no_cache_uses_no_explicit_breakpoint(self):
        original={'instructions':'same instructions','input':[{'role':'user','content':'same task'}],'tools':[]}
        saved=deepcopy(original)
        off=POLICIES['openai-off'].request(original,'attempt-one')
        on=POLICIES['openai-implicit-30m'].request(original,'attempt-two')
        self.assertEqual(off['prompt_cache_options']['mode'],'explicit')
        self.assertEqual(off['input'],on['input'])
        self.assertEqual(off['input'][0],{'role':'developer','content':'same instructions'})
        self.assertNotIn('instructions',off)
        self.assertNotEqual(off['prompt_cache_key'],on['prompt_cache_key'])
        self.assertEqual(original,saved)

    def test_openai_cache_key_stays_within_the_live_api_limit(self):
        for name in ['openai-off','openai-implicit-30m']:
            body={'instructions':'same system','input':[],'tools':[]}
            first=POLICIES[name].request(body,'a'*64)
            repeated=POLICIES[name].request(body,'a'*64)
            second=POLICIES[name].request(body,'b'*64)
            self.assertEqual(len(first['prompt_cache_key']),64)
            self.assertEqual(first['prompt_cache_key'],repeated['prompt_cache_key'])
            self.assertNotEqual(first['prompt_cache_key'],second['prompt_cache_key'])

    def test_existing_breakpoints_cannot_silently_violate_no_cache(self):
        p={'input':[{'role':'developer','content':[{'type':'input_text','text':'t','prompt_cache_breakpoint':{'mode':'explicit'}}]}]}
        with self.assertRaises(ValueError):POLICIES['openai-off'].request(p,'one')
        p={'system':[{'type':'text','text':'t','cache_control':{'type':'ephemeral'}}]}
        with self.assertRaises(ValueError):POLICIES['claude-off'].request(p,'one')

    def test_claude_cache_configuration_is_explicit_and_does_not_mutate_history(self):
        body={'system':'instructions','messages':[{'role':'user','content':'task'}]};saved=deepcopy(body)
        on=POLICIES['claude-automatic-5m'].request(body,'one')
        self.assertEqual(on['cache_control'],{'type':'ephemeral','ttl':'5m'})
        self.assertNotIn('cache_control',POLICIES['claude-off'].request(body,'two'))
        self.assertEqual(body,saved)

    def test_gemini_has_no_falsely_named_no_cache_profile(self):
        self.assertEqual([p.name for p in POLICIES.values() if p.provider=='gemini'],['gemini-implicit'])
        with self.assertRaises(ValueError):complete_cache_schedule([Cell('gemini','gemini-4-hydrogen','summary','gemini-off')],1,'study')

    def test_no_cache_policy_checks_reported_usage_not_just_request_setting(self):
        for policy in ['claude-off','openai-off']:
            POLICIES[policy].validate_usage({'input':10,'output':1,'cached':0})
            for usage in [{'cached':1},{'cached':0,'write_5m':1},{'cached':0,'write_30m':1}]:
                with self.assertRaises(ValueError):POLICIES[policy].validate_usage(usage)

    def test_policy_violation_stops_transport_after_retained_response(self):
        class Recording:
            def __init__(self):self.calls=[]
            def send(self,body,limit):
                self.calls.append(body)
                return {'usage':{'input_tokens':10,'output_tokens':1,'cache_read_input_tokens':1}}
        recording=Recording();wrapped=ControlledTransport(CATALOG['claude'],POLICIES['claude-off'],'one',recording)
        with self.assertRaises(ValueError):wrapped.send({'messages':[]},2048)
        with self.assertRaises(ValueError):wrapped.send({'messages':[]},2048)
        self.assertEqual(len(recording.calls),1)


class ScheduleAndPromptTests(unittest.TestCase):
    def test_four_condition_rounds_balance_positions_mode_order_and_predecessors(self):
        cells=[c for c in proposed_cells() if c.provider in {'claude','openai'}]
        schedule=complete_cache_schedule(cells,12,'frozen-study')
        groups=defaultdict(list)
        for row in schedule:groups[(row['provider'],row['workload'])].append(row)
        for rows in groups.values():
            rounds=defaultdict(list);positions=defaultdict(Counter);predecessors=Counter();orders=defaultdict(Counter)
            for row in rows:
                condition=(row['cache_policy'],row['mode']);positions[condition][row['position']]+=1
                rounds[row['round']].append(row)
            self.assertEqual(len(rounds),4)
            for counts in positions.values():self.assertEqual(counts,{0:1,1:1,2:1,3:1})
            for run in rounds.values():
                for a,b in zip(run,run[1:]):predecessors[((a['cache_policy'],a['mode']),(b['cache_policy'],b['mode']))]+=1
                for policy in {row['cache_policy'] for row in run}:
                    modes=tuple(row['mode'] for row in run if row['cache_policy']==policy)
                    orders[policy][modes]+=1
            self.assertEqual(len(predecessors),12)
            self.assertEqual(set(predecessors.values()),{1})
            for counts in orders.values():self.assertEqual(counts,{('ordinary','code'):2,('code','ordinary'):2})
        self.assertEqual(len(schedule),64)
        self.assertEqual(len({r['attempt'] for r in schedule}),64)
        self.assertEqual(schedule,complete_cache_schedule(cells,12,'frozen-study'))
        self.assertNotEqual(schedule,complete_cache_schedule(cells,13,'frozen-study'))

    def test_missing_full_off_control_cannot_enter_four_condition_matrix(self):
        with self.assertRaises(ValueError):complete_cache_schedule(proposed_cells(),12,'frozen-study')

    def test_duplicate_or_mismatched_conditions_are_rejected_before_scheduling(self):
        cells=[c for c in proposed_cells() if c.provider=='claude']
        with self.assertRaises(ValueError):complete_cache_schedule(cells+[cells[0]],12,'study')
        with self.assertRaises(ValueError):complete_cache_schedule([Cell('claude','claude-sonnet-5-5','summary','openai-off')],12,'study')

    def test_new_description_removes_one_read_example_without_hardcoding_answer(self):
        description=summary_code_description(SUMMARY_CODE)
        self.assertNotIn('Example:',description)
        self.assertIn('same program',description)
        self.assertIn('interpretation',description)
        self.assertIn('Example:',SUMMARY_CODE)
        program=chained_read_program('release-17')
        for answer in ['rollout-17','17.4','02:00','2%']:self.assertNotIn(answer,program)
        self.assertIn('link[1]',program)


if __name__=='__main__':unittest.main()
