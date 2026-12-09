export interface SourceDocument { id: string; title: string; url: string; text: string }
export interface Brief { topic: string; audience: string; durationMinutes: number; abstractWordLimit: number; sources: SourceDocument[] }
export interface ReviewIssue { code: string; claimId: string; severity: string; message: string; suggestedChange: string; evidence?: {path:string;observedText:string;expectedText:string|null}|null }
export interface Finding { id: string; statement: string; sourceId: string; passage: string; limitation: string }
export interface PreviousDraft { title: string; abstractText: string; learningObjectives: string[]; outline: { title: string; minutes: number; description: string }[]; claims: string[] }
export interface ResearchReport { request: { brief: Brief; feedback: ReviewIssue[]; revision: number; requestedChanges?: string; previousDraft?: PreviousDraft | null; editScope?: { editablePaths: string[] } | null }; findings: Finding[] }
export interface TalkProposal { research: ResearchReport; title: string; abstractText: string; learningObjectives: string[]; outline: { title: string; minutes: number; description: string }[]; claims: { id: string; text: string; findingIds: string[] }[] }
export interface ReviewCheck { criterion: string; outcome: string; explanation: string; claimIds: string[]; sourceIds: string[] }
export interface ClaimSupport { claimId:string;outcome:string;explanation:string;evidence:{findingId:string;quote:string}[] }
export interface CommentRevision {runId:string;round:number;draftRevision:number;status:string;explanation:string;path:string|null;afterText:string|null;disposition:string;confirmedBy:string|null;currentIssue:ReviewIssue|null}
export interface ReviewComment {id:string;requestedBy:string;reviewer:string;issue:ReviewIssue;raisedRunId:string;raisedRound:number;beforePath:string|null;beforeText:string|null;required:boolean;history:CommentRevision[]}
export interface ReviewHistory {lineageId:string;round:number;runId:string;comments:ReviewComment[]}
export interface ReviewReport { proposal: TalkProposal; reviewer: string; issues: ReviewIssue[]; summary?: string; checks?: ReviewCheck[];claimSupport?:ClaimSupport[] }
export interface ReviewBundle { proposal: TalkProposal; reviews: ReviewReport[]; issues: ReviewIssue[];reviewHistory?:ReviewHistory|null }
export interface ProposalPackage { proposal: TalkProposal; reviews: ReviewReport[]; issues: ReviewIssue[]; status: string; approvalComment: string;reviewHistory?:ReviewHistory|null }
export interface RecordedEvent { sequence: number; type: string; path: string; message: string; data: unknown; time: string }
export interface RunRecord { id: string; sessionId: string; scenarioId: string; mode: string; createdAt: string; status: string; error: string; request: { brief: Brief; requestedChanges?: string; previousDraft?: PreviousDraft | null; editScope?: { editablePaths: string[] } | null }; result: ProposalPackage | null; pendingApproval: ProposalPackage | null; drafts: TalkProposal[]; reviews: ReviewBundle[]; events: RecordedEvent[]; modelCalls: number; inputTokens: number | null; outputTokens: number | null }
export interface Scenario { id: string; title: string; description: string }
export interface StudioConfig { mode: string; agentVersion: string; springAiVersion: string; sampleBrief: Brief; scenarios: Scenario[] }
export interface RunSummary { id: string; topic: string; status: string; createdAt: string; mode: string; scenarioId: string }
export interface Feature { id: string; name: string; category: string; status: 'verified' | 'implemented' | 'pending'; implementation: string; verification: string; notes: string; liveVerification?: string; liveEvidence?: string }
export interface Coverage { target: string; scope: string; liveProvider: string; features: Feature[] }
export type ViewId = 'workspace' | 'ideas' | 'sources' | 'coverage' | 'history';

export interface TalkIdea {id:string;title:string;angle:string;rationale:string;sourceIds:string[];limitations:string}
export interface IdeaSet {id:string;direction:string;audience:string;sourceMode:string;createdAt:string;sources:SourceDocument[];ideas:TalkIdea[];warnings:string[];approvedIdeaId:string;runId:string;supersededBy?:string;refinement?:{rootId:string;parentSetId:string;parentIdeaId:string;parentTitle:string;instructions:string[];sourcesReused?:boolean}|null}
