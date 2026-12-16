from src.agents.llm_triage_agent import LLMTriagePolicy

policy = LLMTriagePolicy(load_cache_from_file=True)
print('Cache loaded with', len(policy.cache), 'entries')
print('Replay mode:', policy.replay_mode)
