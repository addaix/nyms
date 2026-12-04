# Client data meeting AI models: routes, quasi-identifiers, assurance (research synthesis, 2026-12-04)

*Scope: model tiering by data class, confidential computing as a tier, provider data terms, quasi-identifiers in text sent to models, and the paperwork and explanation a data owner asks for. It serves nyms's quasi-identifier actions and routes table ([ADR 0007](../adr/0007-quasi-identifier-actions-and-routes.md)), and the provider checklists and assurance documents that live outside this repo. Five theme reports were written for it; this synthesis keeps what a user of nyms needs. A reference check opened 37 load-bearing citations: 31 held, 5 held in part (corrected below), 1 did not (dropped). This is research, not legal advice.*

## Summary and recommendation

1. **Route by data class, and treat pseudonymisation as a transform, not as a class.** Published schemes (ISO/IEC 27001 Annex A 5.12, FIPS 199, the UK classification policy, university "which AI tool for which data" tables) converge on three or four ordered levels with handling rules [1][2][3]; none was written for AI, so each needs one added dimension: the model route. nyms ships a four-class table (public, internal, personal, special) against five routes (local, confidential, tenant, contracted cloud, public cloud) as data (`nyms/data/routes.json`, read by `nyms.routes`). Pseudonymised data stays personal data under the GDPR (Art. 4(5), Recital 26), so the table lets personal data reach a contracted cloud route only after pseudonymisation, and special-category data not at all by default.
2. **A route is a model family on a platform under an arrangement, not a provider.** Provider terms moved within weeks in 2026: some frontier models now require 30-day retention and are excluded from zero-data-retention arrangements [4][5]; Anthropic's first-party API offers no EU inference residency (`inference_geo` is `us` or `global`) [6], while EU-regional Claude exists through Google Cloud and Amazon Bedrock regional profiles [7][8]; OpenAI offers EU-regional processing for eligible API organisations [9]. Training on inputs is off by default on business routes and on by default (opt-out) on most consumer routes [4][9][10]. A routes table must therefore classify *routes*, dated, and leave provider facts to a checklist that is re-verified on a schedule.
3. **Confidential computing is a practical middle tier for open-weight models, not yet for frontier closed ones.** Several services offer attested CPU+GPU TEE inference of open-weight models, and the GPU overhead of confidential mode is single-digit percent [11]; the cost premium over ordinary hosting is an estimate (0 to 20%) the theme report could not verify. No frontier closed model is available to an ordinary customer under attestation the customer can verify [13]. The guarantee is against a curious or compromised operator, not against physical-access attacks, which Intel and AMD place out of scope [14][15], nor against a vulnerable inference engine inside the enclave [16]. It stacks with pseudonymisation; it does not replace it.
4. **Quasi-identifiers need actions between "keep" and "replace".** Language models infer location, income and sex from ordinary text with up to 85% top-1 accuracy [17], and subject-level protection fell to 33% in one 2026 evaluation even when over 90% of identifier spans were masked [18]. Dates, places and amounts are the cues that link a narrative to a public record. nyms now shifts every date in a scope by one offset derived from the project key (intervals and order kept, nothing stored, and a date the model computed from the shifted ones shifts back correctly), or generalises dates to month or year. No study isolates the effect of date shifting on model task quality; that it costs little for chronology and summary tasks is an estimate.
5. **Keep risk counting light.** k-anonymity, l-diversity and t-closeness are properties of tables [19][20]; a single contract has no population. For records nyms offers k and sample uniqueness as a group-by, and an independence-based candidate estimate labelled as a rough screen. Population uniqueness needs a model (Rocher et al. estimate 99.98% of Americans re-identifiable from 15 demographic attributes, a modelled figure) [21]. Differential privacy is out of scope: its guarantee concerns inclusion in a dataset, its text-rewriting variants change the facts, and it is not reversible [22].
6. **Assurance is specific, verifiable disclosure, not reassurance.** In the usual engagement the data owner is the controller, the consultancy its processor and the model provider a sub-processor [23][24]; the DPIA is the controller's duty, so the processor's useful contribution is the facts and risks in a form the controller can drop into its own [24][25]. The few experiments found say complete, clear notices raise trust and notices hidden behind a link go unnoticed [26]; the evidence base is thin.

## What already existed

nyms's own research ([terminology and regulation](terminology-and-regulation.md), [surrogates and keys](surrogates-crypto-and-keys.md), [detectors measured](detectors-measured-2026-12-02.md)) covered direct identifiers, the GDPR status of pseudonymised data, surrogate forms and measured detection. ADR 0002 deferred per-type actions such as date generalisation. Nothing in the repo covered routes, confidential computing or quasi-identifier actions.

## Routes and data classes

The table nyms ships (rules: send, pseudonymise first, forbid; a route a class does not list is forbidden; unclassified data counts as personal):

| class | local | confidential | tenant | contracted cloud | public cloud |
|---|---|---|---|---|---|
| public | send | send | send | send | send |
| internal | send | send | send | send | forbid |
| personal | send | send | send | pseudonymise | forbid |
| special (Art. 9, Art. 10, credentials) | send | pseudonymise | send | forbid | forbid |

Each class also lists required controls (for personal data: a lawful basis, a processing agreement, a measured detector recall, the key held locally, an audit log), and `check_route` refuses a route while a control is missing. The split between personal and special follows GDPR Arts. 9 and 10. The table is a default: a data owner's own scheme (its ISO 27001 levels, say) replaces it by passing `table=`.

Evidence on the local-detects, cloud-reasons pattern: a 35B local model caught 96.9% of sensitive occurrences on nyms's synthetic chat and e-mail set against 100% for Claude, and 95.4% against 97.7% on a second set ([detectors measured](detectors-measured-2026-12-02.md)). PAPILLON (a local model rewrites the prompt, a cloud model answers) and Minions (a local model reads long context, a cloud model coordinates) test close relatives of the pattern [27][28]; none tests it end to end on pseudonymised legal or medical documents. That measurement is open.

## Confidential computing

| | protects against | does not protect against |
|---|---|---|
| CPU TEE (Intel TDX, AMD SEV-SNP) with GPU confidential mode | the host software, its administrators, other tenants, memory read at rest or in use | physical interposer attacks on memory buses [14][15], side channels, a vulnerable or malicious inference engine inside the enclave [16], metadata at the gateway, a client that does not check the attestation |

Practical when the task fits an open-weight model, the threat is the provider's staff, a breach or a subpoena of the provider, and the client's tooling verifies attestation against pinned reference values. Not worth it when the task needs a frontier closed model, or when the threat includes physical access by the host (then self-hosting in a controlled facility). Google's confidential GKE nodes with GPUs require choosing a confidential technology the GPU supports, TDX being one [12].

## Quasi-identifiers in nyms

| action | for | reversible | what it keeps | what it loses |
|---|---|---|---|---|
| `shift` | dates | yes, by key | intervals, order, durations | the calendar (weekdays, holidays, tax years) |
| `shift_weeks` | dates | yes, by key | the above and weekdays | 7 times fewer possible offsets |
| `month`, `year` | dates | no | the period | intervals shorter than the bucket |
| `bucket`, `generalise` (functions) | ages, amounts, places in records | no | order of magnitude, region | the exact value |

Design points carried into ADR 0007: one offset per scope (a matter, a project), not per person, so intervals across people hold; one known date in the scope reveals the offset; a date the parser cannot read is tokenised (fail closed); a model's answer that mentions a real date not in the input (a statute's date) is shifted back wrongly, so the policy is for narratives whose dates all come from the documents. HIPAA Safe Harbor's rules (dates to the year, ages over 89 grouped, three-digit ZIP) are the reference point for generalisation levels [29]. Keyed amount scaling, place hierarchies at the policy seam, and an adversarial probe run through a local model are filed as follow-ups.

## Assurance

Documents a data owner and its lawyer ask for, written once and filled per engagement: a roles statement; the Art. 28 processing agreement (the Commission's standard clauses are a base [30]) with an AI schedule (models and route, no training, retention of prompts, outputs and traces, agent permissions, human review, model change as a sub-processor change); the sub-processor list; a data-flow map; a retention and deletion schedule; security measures including custody of the pseudonymisation key; the incident process; the processor's DPIA input; a plain-language AI-use statement the data owner can publish; and a pseudonymisation statement that says what the layer replaces, what it misses, where the key lives, and that the result is pseudonymised, not anonymous. CJEU C-413/23 P makes whether pseudonymised data is personal data depend on the recipient's means, but the controller's transparency duty is judged from the controller's side, so the provider is still named as a recipient [31]. Art. 50 of the AI Act (transparency) has applied since 2 August 2026 [32].

## Open questions

- An end-to-end measurement of "local model pseudonymises, cloud model reasons" on task quality, per task type.
- The effect of date shifting and amount scaling on model task scores (no study found).
- The EDPB's pseudonymisation guidelines were still a consultation version when searched [24].
- Provider subprocessor lists and several certifications could not be read (gated pages).

## REFERENCES

1. [ISMS.online, ISO/IEC 27001 Annex A 5.12, Classification of information](https://www.isms.online/iso-27001/annex-a/5-12-classification-of-information-2022/). A summary; the standard itself was not read.
2. [NIST, FIPS 199, Standards for Security Categorization of Federal Information and Information Systems (2004)](https://csrc.nist.gov/pubs/fips/199/final).
3. [UK Cabinet Office, Government Security Classifications Policy, quick read (2024)](https://assets.publishing.service.gov.uk/government/uploads/system/uploads/attachment_data/file/1166147/Government_Security_Classifications_Policy_Quick_Read.pdf).
4. [Anthropic, API and data retention](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention) and [zero data retention: which products it applies to](https://privacy.claude.com/en/articles/8956058-i-have-a-zero-data-retention-agreement-with-anthropic-what-products-does-it-apply-to). Read 2026-12-04.
5. [Amazon Bedrock, data protection](https://docs.aws.amazon.com/bedrock/latest/userguide/data-protection.html) and [data retention](https://docs.aws.amazon.com/bedrock/latest/userguide/data-retention.html). Read 2026-12-04; the review requirement is documented for the Fable family.
6. [Anthropic, data residency](https://platform.claude.com/docs/en/build-with-claude/data-residency). Read 2026-12-04.
7. [Google Cloud, data governance and zero data retention for Vertex AI](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/data-governance). Read 2026-12-04.
8. [Amazon Bedrock, cross-Region inference](https://docs.aws.amazon.com/bedrock/latest/userguide/cross-region-inference.html). Read 2026-12-04.
9. [OpenAI, data residency guide (API)](https://developers.openai.com/api/docs/guides/data-residency) and [your data (API)](https://developers.openai.com/api/docs/guides/your-data). Read 2026-12-04.
10. [Mistral AI, do you use my data to train your models?](https://help.mistral.ai/en/articles/347617-do-you-use-my-user-data-to-train-your-models). Read 2026-12-04.
11. [Confidential computing on NVIDIA Hopper GPUs: a performance benchmark study, arXiv 2409.03992](https://arxiv.org/abs/2409.03992).
12. [Google Cloud, Confidential GKE Nodes with GPUs](https://docs.cloud.google.com/kubernetes-engine/docs/how-to/gpus-confidential-nodes).
13. [Anthropic, confidential inference via trusted virtual machines (research)](https://www.anthropic.com/research/confidential-inference-trusted-vms); [CryptoBriefing, OpenAI tests private inference with select customers](https://cryptobriefing.com/openai-tests-private-inference-customers/); [Is private inference real yet? (community tracker, snapshot 2026-12-02)](https://amiller.github.io/awesome-private-inference).
14. [Battering RAM](https://batteringram.eu/) and [WireTap](https://wiretap.fail/). 2025.
15. [TEE.fail](https://tee.fail/). 2025.
16. [Cloud Security Alliance, research note: confidential AI under pressure, SGLang RCE and SEV-SNP attacks (2026)](https://labs.cloudsecurityalliance.org/research/csa-research-note-confidential-ai-inference-tee-limits-20261/).
17. Staab R, Vero M, Balunović M, Vechev M. [Beyond memorization: violating privacy via inference with large language models](https://arxiv.org/abs/2310.07298). ICLR 2024.
18. Oh MS, Kim DY, Oh H, et al. [Subject-level inference for realistic text anonymization evaluation](https://arxiv.org/abs/2604.21211). ACL 2026.
19. Sweeney L. k-anonymity: a model for protecting privacy. Int J Uncertainty Fuzziness Knowledge-Based Syst. 2002;10(5):557–70. Not reopened for this synthesis.
20. Machanavajjhala A, Gehrke J, Kifer D, Venkitasubramaniam M. l-diversity: privacy beyond k-anonymity. ACM TKDD. 2007. Not reopened for this synthesis.
21. Rocher L, Hendrickx JM, de Montjoye YA. [Estimating the success of re-identifications in incomplete datasets using generative models](https://www.nature.com/articles/s41467-019-10933-3). Nat Commun. 2019;10:3069.
22. Utpala S, Hooker S, Chen PY. [Locally differentially private document generation using zero shot prompting](https://arxiv.org/abs/2310.16111). 2023.
23. [EDPB, Guidelines 07/2020 on the concepts of controller and processor in the GDPR](https://www.edpb.europa.eu/our-work-tools/our-documents/guidelines/guidelines-072020-concepts-controller-and-processor-gdpr_en).
24. [EDPB Support Pool of Experts, AI privacy risks and mitigations: large language models (2025)](https://www.edpb.europa.eu/system/files/2025-04/ai-privacy-risks-and-mitigations-in-llms.pdf). The views are the author's, not the Board's.
25. Datatilsynet (Denmark), list of processing activities always subject to a DPIA (18 September 2020), published on [datatilsynet.dk](https://www.datatilsynet.dk/).
26. Gistri et al. [How communicating about the privacy notice impacts trust: the role of clarity (2025)](https://u-pad.unimc.it/bitstream/11393/352831/6/How%20Communicating%20about%20the%20Privacy_Gistri_2025.pdf); [Bolder is better: raising user awareness through salient and concise privacy notices, arXiv 2101.08021](https://arxiv.org/pdf/2101.08021).
27. Siyan L, et al. [PAPILLON: privacy preservation from internet-based and local language model ensembles](https://arxiv.org/abs/2410.17127). NAACL 2025.
28. Narayan A, Biderman D, Eyuboglu S, Ré C, et al. [Minions: cost-efficient collaboration between on-device and cloud language models](https://arxiv.org/abs/2502.15964). ICML 2025.
29. [45 CFR 164.514(b)(2), HIPAA Safe Harbor (Cornell LII)](https://www.law.cornell.edu/cfr/text/45/164.514).
30. [Commission Implementing Decision (EU) 2021/915, controller-processor standard contractual clauses](https://eur-lex.europa.eu/eli/dec_impl/2021/915/oj).
31. [Clifford Chance, pseudonymised data after EDPS v SRB (CJEU C-413/23 P, 4 September 2025)](https://www.cliffordchance.com/insights/resources/blogs/talking-tech/en/articles/2025/09/pseudonymized-data-after-edps-v-srb.html).
32. [AI Act, Article 50 (artificialintelligenceact.eu)](https://artificialintelligenceact.eu/article/50/).
