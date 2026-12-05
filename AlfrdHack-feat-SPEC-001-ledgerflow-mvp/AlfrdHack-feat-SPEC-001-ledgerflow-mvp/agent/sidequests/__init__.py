"""Side quests: optional trust scenarios from the pack, each behind its own endpoint.

Every quest returns the same shape so one screen can render all of them:
{id, title, verdict, held, sections:[{heading, rows:[{label, value, note, sources:[...]}]}],
 assumptions:[str], questions:[{ask, question}]}
"""
