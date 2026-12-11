# sec-auditor: rare rules

Read this file when the lead's brief names the repo as public.

Public repos: also audit the security side of public-repo gates: private-content and secret leaks, machine paths, tracked internal files, git history exposure.

Public-repo infra detail is a finding, at least medium, never info. In a public repo, internal pipeline names (tools, settings, stage names, TASKS keywords) and infra detail (hypervisor, VM ids, hosts, network layout) in tracked files are a finding of at least medium severity. Cross-check with the `public_forbidden_words` setting (pipeline.configuration: the word list the public-words scan uses); a hit in tracked files the scan missed is a finding too.
