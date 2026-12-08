/** Words for an application form's questions. Each key is a machine-readable value from the API. */

import type { FieldType, Topic } from "@/api/forms";

export const TOPIC_LABELS: Record<Topic, string> = {
  salary: "Salary",
  work_authorisation: "Work authorisation",
  sponsorship: "Sponsorship",
  location: "Where you live",
  relocation: "Relocation",
  start_date: "Start date",
  links: "Links",
  personal: "Only you can answer",
  demographic: "Voluntary self-identification",
  document: "A file to upload",
  motivation: "Why this company",
  experience: "About your work",
};

/** Who answers a question of each topic, said under its topic. */
export const TOPIC_ANSWERED_BY: Record<Topic, string> = {
  salary: "Answered from your application facts.",
  work_authorisation: "Answered from your application facts.",
  sponsorship: "Answered from your application facts.",
  location: "Answered from your application facts.",
  relocation: "Answered from your application facts.",
  start_date: "Answered from your application facts.",
  links: "Answered from your CV details.",
  personal: "Never drafted: only you know.",
  demographic: "Never drafted, never kept.",
  document: "Upload a file filed with this application.",
  motivation: "Drafted from your bullets and the posting.",
  experience: "Drafted from your bullets.",
};

export const TOPIC_ORDER: Topic[] = [
  "experience",
  "motivation",
  "salary",
  "work_authorisation",
  "sponsorship",
  "location",
  "relocation",
  "start_date",
  "links",
  "personal",
  "document",
  "demographic",
];

export const FIELD_TYPE_LABELS: Record<FieldType, string> = {
  text: "Short text",
  paragraph: "Paragraph",
  choice: "Choice",
  yes_no: "Yes or no",
  number: "Number",
  file: "File",
};

export const ANSWER_FROM_LABELS: Record<string, string> = {
  fact: "From your application facts",
  saved: "Your saved answer",
  writer: "Drafted from your bullets",
  person: "Your words",
};

/** What is wrong with an answer as a whole, besides its sentences. */
export const ANSWER_PROBLEMS: Record<string, string> = {
  too_long: "It is longer than the form allows.",
  not_an_option: "It is not one of the question's options.",
};

export const FORM_OUTCOMES: Record<string, string> = {
  unavailable: "The model is not set up on this instance: add the questions or write the answers here.",
  over_budget: "Today's model calls are used up: add the questions or write the answers here, or try tomorrow.",
  paused: "The owner has paused this task: add the questions or write the answers here.",
  refused: "The model declined: add the questions or write the answers here.",
  invalid: "The model's answer could not be used: try again, or carry on by hand.",
  truncated: "The model's answer was cut off: try again with fewer questions, or carry on by hand.",
  error: "The model could not be reached: try again, or carry on by hand.",
  stalled: "The worker did not finish in time: try again.",
  no_questions: "No question was found in the paste. Add them by hand.",
};
