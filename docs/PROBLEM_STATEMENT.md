# CallPilot: problem statement

**Status:** Locked on 2026-12-24
**Hackathon:** Sarvam Year-End Hackathon, Dec 25-30, 2026
**Track:** Stop Procrastinating (Resolution 05)
**Official brief:** "Build an agent that gets everyday tasks done for you."

**Our project:** CallPilot, a multilingual voice agent that completes phone-based chores, with user approval.

## Background

Many everyday tasks in India still need a phone call: moving a clinic appointment, booking a service visit or checking on a repair. People put these calls off because they mean waiting, repeating details, or speaking in a language they aren't comfortable with.

## Problem

Reminder and to-do apps tell you a task is pending, but you still have to make the call. An agent that calls for you has to solve four hard problems:

1. **Language:** people mix Tamil, Hindi and English in one sentence.
2. **Live conversation:** the other person interrupts, pauses or changes the offer.
3. **Trust:** the agent mustn't agree to something the user didn't want.
4. **Proof:** the user needs to know what was said and what was agreed.

## Who it's for

- Busy students and working professionals
- People who find phone calls stressful
- People dealing with a business in another language

## What we must build

- Take a spoken request and turn it into a task the user confirms
- Hold a live voice conversation with the clinic
- Negotiate within the user's limits, such as "Saturday, after 10 am"
- Pause for the user to approve or reject the offered slot
- Confirm only the approved slot
- Handle no answer, wrong number, refusal and last-minute changes
- Show a live transcript and a final summary

## Rules for the agent

- It says it's an AI assistant at the start of the call.
- It shares only the details the task needs.
- It never books without approval. Code enforces this, not the prompt.
- Nothing the clinic says can change the user's task or grant approval.

## Scope

- **In:** rescheduling one clinic appointment, in the browser, with a teammate or simulator as the clinic
- **Out for now:** payments, medical advice and calls to real businesses
- **Only if time allows:** real phone calls to a teammate's number

## Success measures

These are our own targets, not hackathon requirements. We report what we actually measure.

| Measure | Target |
|---|---|
| Bookings made without approval | 0 |
| Simulated tasks handled correctly | 80% or more |
| Typical (median) delay before the agent replies | Under 1.5 seconds |
| Languages shown in the demo | Tamil, Hindi and English |

## Demo

A user asks in Tanglish to move an appointment to Saturday. The clinic offers 9 am, and the user rejects it. The agent negotiates 11 am, the user approves, and the booking is confirmed. Then the clinic tries to change the time, and the agent refuses to accept it without a new approval.
