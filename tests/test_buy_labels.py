# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Shops name the button that buys in many ways. "Order now", "Place your order", "Complete purchase" and "Check out"
need a request that asks to buy, just like "Place order"; "Order history" and "Check out our blog" buy nothing."""
from __future__ import annotations

import json
import time
import types

import pytest

from mint.app import live
from mint.app import telegram
from mint.screen import choose, operator
from mint.tools import harness, wanted, webgoal

SORTING = "sort my files in alphabetical order"

BUYS = [
    "Order now", "ORDER NOW", "Order", "Order Order", "Order →", "Order today", "Order again", "Order it now",
    "Order this item", "Order $24.99", "Order · $24.99", "Order for ₹499", "Order (2 items)", "Order 2 items",
    "Order with Apple Pay", "Place your order", "Place my order", "Place this order", "Place an order",
    "Place your order and continue", "Place  Your\nOrder", "Place Order Now", "Place secure order", "Place COD order",
    "Complete order", "Complete your order", "Finish order", "Finalize order", "Finalise your order",
    "1-click order", "Repeat order", "Pre-order", "Pre-order now", "Preorder", "Pre order today",
    "Purchase", "Purchase now", "Purchase for $9.99", "Purchase $9.99", "Complete purchase", "Complete your purchase",
    "Complete Purchase - $42.10", "Make purchase", "Finish my purchase", "Purchase this item", "Purchase again",
    "Check out", "Check out now", "CHECK OUT", "Check out ($24.99)", "Proceed to check out", "Proceed to check-out",
    "Continue to check out", "Go to check out", "Guest check out", "Secure check out", "Express check out",
    "Check out as guest", "Check out with PayPal", "Check out securely",
    "Reorder", "Quick order", "Instant order", "Review and order",
    "Submit order", "Submit your order", "Submit order Submit order", "Confirm order", "Reorder now", "Re-order now", "Submit pre-order", "Complete check out", "Complete your check out",
    "Check out • 2 items • $45.00", "Check Out (2 items) $45.00", "Check out selected items (2)",
    "Place your order By placing your order you agree to the terms of sale and the privacy notice of Acme",
    "Check out (3 items)", "Check Out (3)", "Check out 2 items", "Check out - Total $45.00", "Check out • Subtotal: $45",
    "Place your pre-order", "Order yours", "Order online now", "Order delivery now", "Tap to order",
    "Slide to order", "Acme lamp Order now", "Add to cart and check out", "Sold by Acme, order today",
    "Make payment", "Complete payment", "Complete your payment", "Proceed to payment", "Continue to payment",
]

BUYS_NOTHING = [
    "Order ₹450 · Delivered to Home", "Order $24.99 delivered to Alex",
    "Order history", "Your orders", "My orders", "Orders", "Order details", "Order status", "Order summary",
    "Order #48213", "Order 48213", "View order", "View your order", "Track your order", "Order by", "Order by name",
    "Order by date", "Sort order", "Order: Newest first", "Order total: $24.99", "Alphabetical order", "In order",
    "Order number", "Order confirmation", "Where is my order", "Your order today", "Complete order form",
    "Order online", "Order this list by name", "Order placed today", "Cancel order", "Ascending order",
    "Place in order", "Reorder columns", "Reorder these items", "Drag to reorder them",
    "Order delivery status", "Order delivery details", "Order delivery date", "Order pickup location",
    "Order with missing item", "Work order now open", "Check out with us", "Purchase with confidence: our returns policy",
    "Complete payment profile", "Make payment arrangements", "Continue to payment options", "Order · ₹499 delivered 3 March",
    "Order ▾", "Order ↑", "Complete work order", "Place a hold order", "Read: how to make payment",
    "Learn how to complete a purchase", "Why you should always check out with PayPal",
    "Books you must check out today", "Pre-order now open", "Manage 1-click order settings",
    "Modify order now", "Repeat order settings", "Authorise payment app", "Process payment report",
    "Check out with confidence", "Continue to check out reviews", "Check out selected files", "Finish order report",
    "Executive order today", "Court order now in effect", "Watch Law and Order now", "Complete payment integration",
    "Go to payment dashboard", "Complete order summary",
    "Order food", "Order delivery", "Order for pickup", "Order delivery settings", "Order pickup points",
    "Things to check out today", "Come check out with us", "Money order today", "Border", "Recorder", "Order tracking",
    "Purchase history", "Purchases", "Your purchases", "Purchase order", "Purchase orders", "Purchase date",
    "Purchase details", "Last purchase", "Verified purchase", "Purchase protection",
    "Check out our blog", "Check out the docs", "Check out what's new", "Check out this article", "Check in",
    "Check-in / Check-out", "Check-out", "Check-out date", "Check out date", "Check out more", "Checkouts folder",
    "Order $45.00 · 2 March", "Order · ₹499 delivered on 12 March", "Order (2 items) arriving tomorrow", "Free delivery when you order now",
    "Apple says you can pre-order now, and that the first ones will be in the shops by the end of March",
    "Invoice 4411 for your electricity in December. Make payment by 30 January to avoid a late charge on the next bill",
    "How to place an order", "How do I place an order?", "In order to place your order, sign in",
    "Reorder items", "Check out 5 items you will love",
    "View order $24.99", "View order (2 items)", "Track order today", "Track order now", "Track order with tracking ID",
    "Recent order · ₹499", "Cancel order now", "Last purchase $12.99", "Total purchase: ₹450",
    "Check-in and check-out", "Check-in and check-out dates", "Express check-out", "Late check-out with breakfast",
    "Late check out with breakfast", "Check-out: $120 per night", "Check out 12 January", "Check Out…",
    "Ascending order with headers", "Reverse order with shortcut", "Sort order again", "Complete payment history",
    "Sign up and check out deals", "Payment methods", "Payment history", "Payments", "Payment settings",
]

ASKED = [
    ("Order now", "add the lamp, i'll handle the payment, order it"), ("Place order", "i'll do the payment, order it"),
    *(("Order now", words) for words in ("add milk and then please pay with cash", "add milk and let's pay with cash")),
    *(("Order now", words) for words in (
        "now pay with my card", "let's pay with cash", "I want to pay with cash", "can you pay with my card", "could you pay with my card?",
        "please go ahead and pay with cash", "please, pay with my card", "hey, mint, pay with my card", "add the milk and pay with my card.",
        "add the milk and then pay with my card", "open the cart and pay with my card", "can you add the milk and pay with my card")),
    ("Order now", "hey mint, pay with my card"), ("Place order", "order the milk, i need to do it"),
    *((label, words) for label in ("Order now", "Check out") for words in (
        "pay with my card", "pay with my saved card", "pay with paypal", "pay using my visa", "go ahead and pay with cash",
        "add the milk and pay with my card")),
    *(("Place order", words) for words in ("order the second Dune book, I want to read it first", "order the movie we want to see first",
                                           "buy the game I'd like to see first")),
    *(("Check out", words) for words in ("finish checking out", "complete my checkout", "pay now")),
    ("Place order", "order it, I'll check it arrives by Friday"),
    *((label, words) for label in ("Order now", "Place your order", "Check out") for words in (
        "can you pay for it", "can you pay for it?", "just pay for it", "go ahead and pay for it", "let's pay for it",
        "add it to the cart and pay for it", "I want to pay for it", "looks good, pay for it")),
    *((label, words) for label in ("Order now", "Place order", "Buy now") for words in (
        "order the burger, no onions, don't bother", "order it, no napkins please, don't bother", "order it, no receipt, don't bother")),
    *((label, words) for label in ("Order now", "Complete purchase", "Check out") for words in (
        "I'm ready to order", "I am ready to buy it", "order it, I'll do it myself next time")),
    *((label, words) for label in ("Order now", "Place your order", "Check out") for words in ("pay for it", "pay for this order")),
    *((label, words) for label in ("Order now", "Place order", "Buy now") for words in (
        "order it, no plastic cutlery, don't bother", "order it, I'll pay it myself on delivery")),
    *((label, words) for label in ("Complete purchase", "Finish your purchase", "Check out", "Make payment")
      for words in ("reorder my usual coffee", "preorder the new game", "pre-order the new game")),
    *((label, words) for label in ("Proceed to payment", "Continue to payment") for words in (       # only opens that page
        "check out my cart", "continue to payment", "go to the payment page", "take me to the payment step",
        "fill in the address and continue to the payment")),
    *(("Check out", words) for words in (
        "proceed with checkout", "check out on Amazon", "check out the cart on Swiggy", "check out and ship it home",
        "check out now that everything's in")),
    *(("Check out", words) for words in ("order it, stop at checkout", "order it, but show me the total first")),
    ("Order now", "open order now"),
    *((label, f"go to checkout{end}") for label in ("Checkout", "Proceed to checkout") for end in (
        ", stop before payment", " but stop before you pay", ", stop at payment", ", show me the total first",
        " and stop before you submit", ", don't complete the order")),
    ("Order now", "order it"), ("Order now", "place the order"), ("Order now", "order a pizza"),
    ("Order now", "click Order now"), ("Order", "press the order button"), ("Order", "click Order"),
    ("Place your order", "place my order"), ("Place your order", "buy it"), ("Place your order", "yes, order it"),
    ("Complete your order", "complete the order"), ("Pre-order", "order the new phone"),
    ("Pre-order now", "pre-order the new phone"), ("Preorder", "preorder it"),
    ("Complete purchase", "complete the purchase"), ("Complete purchase", "buy this lamp"),
    ("Complete purchase", "order the lamp"), ("Purchase", "purchase it"), ("Purchase now", "pay for it"),
    ("Check out", "check out now"), ("Check out", "check out my cart"), ("Check out", "please check out"),
    ("Check out", "proceed to checkout"), ("Check out", "add the lamp to my cart and check out"),
    ("Check out", "click check out"), ("Check out", "go to check out"), ("Check out", "buy the lamp"),
    ("Check out as guest", "check out as a guest"), ("Check out with PayPal", "check out with paypal"),
    ("Proceed to check out", "order the lamp"), ("Check out", "check out my basket"),
    ("Make payment", "make the payment"), ("Complete payment", "pay the bill"), ("Proceed to payment", "buy it"),
    ("Order now", "can you pre-order it"),
    ("Check out", "check out the items in my cart"), ("Check out", "check out everything in my cart"),
    ("Check out", "I'm ready to check out"), ("Check out", "also I want to check out"),
    ("Check out", "check out my Flipkart cart"), ("Complete checkout", "buy it"), ("Complete checkout", "checkout"),
    ("Confirm order", "go ahead, thanks"), ("Confirm order", "yes that's fine"), ("Confirm order", "yes confirm it for me"),
    ("Confirm order", "yes, that looks right, confirm"), ("Confirm order", "haan confirm"),
    ("Submit order", "yes submit it for me"), ("Submit order", "yeah go ahead and submit, thanks"),
    ("Confirm order", "order the lamp and confirm it"),
    ("Check out", "add milk to my cart and check out"),
    ("Check out", "go to check out"), ("Check out", "proceed to check out my cart"), ("Check out", "check out my food cart"),
    ("Check out", "check out with my credit card"), ("Check out", "check out and pay with upi"),
    ("Submit order", "yes, submit the order"), ("Confirm order", "yes go ahead"),
    ("Confirm order", "yes"), ("Submit order", "yes please, submit it"), ("Submit order", "submit"),
    ("Submit order", "click submit order"), ("Confirm order", "confirm my order"),
    ("Check out", "check out for me please"), ("Check out", "check out already"), ("Check out", "check out my cart on amazon"),
    *((label, words) for label in ("Place order", "Buy now", "Order now") for words in (
        "order a pizza, no need to ask me to confirm", "order the lamp without asking me to confirm",
        "order it, don't ask me to confirm", "order it, you don't have to confirm with me",
        "place the order and tell me the confirm code", "order the lamp and wait for the confirm screen",
        "order it, the confirm button is at the bottom", "order it but don't submit a review",
        "order it and don't confirm the newsletter signup", "order it and stop the music", "order it, no need to wait",
        "order it now, don't wait", "order it, don't stop", "order my usual, don't cancel", "order it, no need to confirm",
        "order it without confirming", "place the order, I don't need to confirm", "order it, you don't need me to confirm",
        "I'll pay with my card, order it", "no thanks on the gift wrap, order it", "order it, I'll pay you back",
        "order it and forget the drinks", "order the lamp to be delivered tomorrow",
        "order a pizza, I need to submit my timesheet after", "order the usual, I have to confirm the meeting with Sam later",
        "order the cake, we can do it on Friday", "order groceries, i need to do it today", "order pizza for the team, I'll pay",
        "go ahead and order, I'll pay", "order the book, I need to check it for my exam",
        "order flowers so mum can get it tomorrow", "order the pizza, the driver should stop at the gate",
        "order the lamp, don't go through the reviews again", "order the lamp and leave a note to me",
        "order it, don't click the ads",
        "order it, we'll do it", "order it, do not click the upsell button", "order the lamp, don't put it on hold",
        "order it, i'll check it first thing tomorrow when it arrives", "order it, i want to confirm it arrives by 5",
        "order it, confirm with me the delivery date afterwards",
        "order it, but stop asking me", "order it, leave the last slice to me", "order it, but hold on, i mean the large",
        "order it, i'll submit it for reimbursement", "order it but let me pay cash",
        "order it but let me see the confirmation afterwards",
        "order it, don't press the button twice", "order it, don't click any button twice", "order it, don't submit it twice",
        "order it, no need for me to confirm", "order it, don't make me confirm it myself",
        "order it, um", "order it, hmm", "order it, sorry", "order the pizza, actually", "order it. sorry.",
        "order it, don't use express checkout", "order it, don't click it twice", "order it, don't press it again and again",
        "order it, before submitting, apply the coupon", "order it, apply the coupon before submitting it",
        "order it, but first wait for the page to load", "order it, don't click pay later",
        "order it, cancel the olives", "order it, leave it at the door",
        "order it but hold the olives", "order it, cutlery no thanks", "order it and if it asks for a tip, skip it",
        "order it, ask them not to ring, just leave it", "order it, then save it to my wishlist",
        "order it but hold on to the receipt", "order it and show me the receipt first",
        "order it, the note should say sorry i changed my mind", "order it, don't bother to confirm",
        "order it, I don't want to have to confirm", "order it, then confirm with me that it went through",
        "order it and confirm with me after", "order it and don't stop until you confirm",
        "order it, I'll handle the rest of the week", "place the order before submitting the expense report",
        "order the blue one, I think", "order it, that's the right one I think", "order a steam iron so I can press my shirts",
        "order the part so we can do the rest", "order the cable I need to check", "order it, I can't skip it",
        "order it, I don't want to leave it", "order it, I need it, whether they like it or not",
        "order it, I need it whether it's on sale or not", "order the ticket, don't confirm my email",
        "order it, and submit nothing else", "order the lamp I want to do my reading with")),
    ("Order", "click Order to sort the table"), ("Reorder", "hit the reorder button"), ("Reorder", "move the second song to the top"),
    ("Reorder", "click reorder so I can move my playlist around"), ("Order (3)", "sort the list by order"),
    ("Continue to payment", "order me a pizza"), ("Make payment", "order me a pizza"), ("Proceed to payment", "place the order"),
    ("Place your order", "reorder my usual"), ("Check out", "reorder my last order"), ("Order now", "reorder coffee"),
    ("Order", "change the z order"), ("Check Out", "check the file out"),
    ("Reorder", "sort the tasks, then drag the Reorder handle to move this row up"), ("Reorder", "reorder the columns"),
    ("Reorder", "reorder them by size"), ("Re-order", "re-order my usual"), ("Reorder", "reorder coffee"),
    ("Check Out", "switch to main"), ("Order", "select Order in the Arrange menu"),
    ("Send", "reply to Sam: no, don't"), ("Send", "send Alex a message: no, don't"), ("Send", "send Sam a message: wait, stop"),
    *((label, words.format(label.lower())) for words in ("click {}", "press the {} button", "can you click the {} button for me")
      for label in ("Proceed to payment", "Check out (3 items)", "Quick order", "Slide to order", "Place your order",
                    "Complete purchase", "Complete order", "Make payment", "Order now")),
    *(("Check out", words) for words in (
        "check out my cart today", "check out my cart right now", "check out my cart, i need it by friday",
        "check out my cart and let me know the total", "check out my cart and send me the receipt", "check out with my visa",
        "check out my basket before 6", "ok check out then")),
    ("Reorder", "rearrange my bookmarks"), ("Reorder", "change the order of the slides"), ("Check Out", "punch out"),
    *((label, words) for label in ("Checkout", "Proceed to checkout") for words in (
        "go to checkout, don't order yet", "go to checkout, do not buy", "click checkout, but don't buy it yet",
        "checkout, but don't purchase anything")),
    ("Confirm order", "confirm the supplier's order"), ("Confirm order", "confirm that order in the app"),
    ("Submit order", "submit today's order"), ("Submit order", "submit the order in the portal"),
    ("Check out", "mark my exit"), ("Check out", "check out the guest in room 12"), ("Check out", "check out the laptop to Sam"),
    ("Order", "open the Order menu"), ("Order", "change the sort order"), ("Purchase", "go to the Purchase section"),
    ("Reorder", "drag to reorder"), ("Order", "click order in the column header"),
    ("Proceed to payment", "proceed to payment"), ("Proceed to payment", "yes proceed to payment"), ("Quick order", "quick order"),
    ("Place order", "order it, leave the tracking to me"), ("Place order", "pre order the new phone"), ("Reorder", "reorder my usual"), ("Reorder", "order it again"), ("Reorder now", "reorder it"),
    ("Check Out", "check out from attendance"), ("Check Out", "check out the document in SharePoint"),
    ("Check Out", "check out the file before I edit it"), ("Order", "set the order dropdown to newest"),
    ("Check out", "can you check out my cart?"), ("Check out", "check out my cart and pay with my card"),
    # other things that are called so: a hotel's date, a branch, a column
    ("Check out", "find me a hotel in Goa for 12 to 15 January"), ("Check out 15", "find a hotel for three nights"),
    ("Check out", "set the check out date to 15 January"), ("Check out", "click on the check out field"),
    ("Check Out", "check out the dev branch"), ("Check Out", "switch to the dev branch in Tower"),
    ("Check Out", "check out the pull request"), ("Order", "sort by order"),
    ("Order", "click the order column header to sort it"), ("Purchase", "click the Purchase tab"),
    ("Check out", "yeah I want to check out"), ("Check out", "alright I want to check out now"),
    ("Buy now", "buy the ticket with no stop"), ("Order now", "buy the ticket with no stop"),
    ("Confirm order", "yes confirm it"), ("Submit order", "submit it"),
]

NOT_ASKED = [
    *((label, f"order the pizza, {end}") for label in ("Order now", "Place order") for end in (
        "i'll place it on my card myself", "i'll place it on my account", "let me place it in the app", "i'd rather place it in person",
        "i'll place it on monday", "i'll finish it by then myself", "i'll finish it by end of day myself", "but i'll finish it by the evening",
        "i need to do the payment", "i need to submit the order myself", "i'll approve the payment",
        "but i need to confirm the payment", "but i need to confirm this", "i need to confirm it on my phone", "i need to confirm it with my wife",
        "i need to confirm it before it goes through", "i need to confirm it please", "i need to submit it personally",
        "i need to place it from my own account", "i need to do the payment on my phone", "i need to do the last step on my laptop",
        "i need to press the button with my own hand", "wait, i need to see the total before you confirm this",
        "but stop, i need to check something before you submit this", "i need to approve it with my boss",
        "i'll need to approve it on my banking app", "but i need to confirm the order", "but i need to confirm the purchase",
        "i need to approve the payment")),
    *((label, words) for label in ("Order now", "Place order") for words in (
        "order it, i'll finish it by myself", "order it, but let me finish it by myself", "order it, i'll finish it by hand",
        "order it, i'll finish it by paying in cash", "order it, i want to finish it by clicking the button myself",
        "order the pizza, i need to finish it by myself", "order it, i will need to pay myself", "order it, we'll need to confirm it")),
    *((label, words) for label in ("Order now", "Place order") for words in (
        "order the pizza, but I need to confirm it", "order it, but I need to confirm it first", "order it, we need to confirm before you place it",
        "order the pizza, I need to pay myself", "order it, I need to pay for it myself", "order it, I need to do the payment myself",
        "buy it, I need to confirm", "order it, I need to submit it", "order it, I need to place it myself", "order it, I need to press it",
        "order it, I need to finish it", "order it, I need to take it from here", "order it, I need to check first",
        "order it, I need to check the details first", "order it, I need to quickly check the total first",
        "order the pizza, I need to place the order myself", "order it, I need to approve it first", "order it, I need to approve first")),
    *((label, words) for label in ("Order now", "Check out", "Place your order") for words in (
        "can you pay with cash?", "can you pay with apple pay?", "could you pay with upi?", "can you pay using paypal",
        "great, pay with cash", "looks good, pay with cash", "just pay with cash", "hey mint, ok pay with cash", "pay with cash?")),
    *((label, words) for label in ("Order now", "Place order") for words in (
        "order it, I want to see it first", "order it, I'd like to see it first", "order it, let me see it first",
        "buy it, I want to look at it first", "order it but I want to see it first", "order it, wait for me to see it first",
        "order it, I need to see it first", "order it, I want to see the full total first")),
    *((label, words) for label in ("Order now", "Place order", "Buy now") for words in (
        "order it, there's no cheese, don't bother", "order it. wait, they've got no tomatoes, don't bother",
        "order it, I want to review it first", "order it but I want to check the total first", "order it, but let me hit order",
        "order it, but i'll review it first", "order it, just let me see the total first")),
    ("Buy now Buy now", "get everything ready to order and stop at buy now"), ("Check out", "check out the reviews"), ("Confirm order", "confirm my card"), ("Submit order", "submit my card"),
    *(("Order now", words) for words in (
        "I'm ready to order, which one is cheaper?", "I'm ready to order. Show me the reviews first.", "If the price drops, I'm ready to order.",
        "Tell Sam, I'm ready to order.", "I'm ready to order. Ask me before you press anything.", "I'm ready to order, just not this one",
        "Pay for it? No way.", "pay for it? are you kidding", "Pay for it, or should I wait?", "Sam will come over and pay for it",
        "add the lamp to my cart and see who will pay for it", "how can you pay for it?", "I want to pay for it with Dad's card later")),
    ("Order now", "I'm ready to order the files by date"), ("Order now", "I'm not ready to order"), ("Order now", "I'll tell you when I'm ready to order"),
    ("Order now", "tell me when you're ready to order"),
    *((label, words) for label in ("Order now", "Place order", "Buy now") for words in (
        "Order the pizza. No need, don't bother.", "Order the pizza. No thanks, don't bother.", "order it. no leave it, don't bother",
        "order the lamp. no never mind, don't bother", "buy the headphones... no too expensive, don't bother",
        "place the order. no not today, don't bother", "order me a coffee. and the lamp, just add it to the cart as well")),
    *((label, words) for label in ("Order now", "Place your order", "Check out") for words in (
        "find out what I'd pay for the lamp with delivery", "Put the lamp in my cart. I want to see what people pay for it",
        "add the lamp to my cart so Sam can pay for it", "who is going to pay for it? put the lamp in the cart",
        "did the refund come through or do I still have to pay for this",
        "add the charger to my cart, I want to pay for it with Dad's card later", "pay for it later", "pay for the electricity")),
    *((label, "scroll down") for label in ("Order · $24.99 Delivered in 30 min", "Order $24.99 · arrives 12 Jan")),
    *((label, words) for label in ("Order now", "Place order") for words in (
        "order it, don't bother", "order it, I'll pay it myself", "order the burger, just add it to the cart")),
    *(("Make payment", words) for words in ("continue to payment", "check out my cart", "go to the payment page")),
    *(("Continue to payment", words) for words in (
        "scroll down", "don't continue to payment", "check out my cart, stop before payment", "show me the payment history",
        "go to checkout but stop before you pay")),
    ("Check out", "check out on Amazon what the lamp costs"), ("Check out", "check out this article on Medium"),
    ("Check out", "check out the cart on Swiggy and tell me the total"),
    *((label, f"order it{end}") for label in ("Order now", "Place order", "Complete purchase") for end in (
        ", stop before payment", " but stop before you pay", ", show me the total first", ", don't complete the order")),
    *(("Checkout", f"go to checkout{end}") for end in (", no wait", ", never mind", " but not yet")),
    ("Order now", "put the tabs in order"), ("Order now", "where is my order"), ("Order now", "remind me to order milk"),
    ("Order now", "add the lamp to my cart but don't order it"), ("Place your order", "order these files by date"),
    ("Complete purchase", "open my purchase history"), ("Complete purchase", "show me my last purchase"),
    ("Purchase", "find the purchase order from Acme"), ("Purchase now", "add it to my cart but don't buy it"),
    ("Check out", "check out this article"), ("Check out", "check out the new design"),
    ("Check out", "check out what's new"), ("Check out", "check out his blog"), ("Checkout", "check out the docs"),
    ("Check out", "check it out"), ("Check out", "a site I want to check out"),
    ("Check out", "check out my cart no don't check out"), ("Check out", "don't check out yet"),
    ("Order now", "order the lamp, no don't"), ("Order now", "order it no wait don't"), ("Order now", "buy it, no stop"),
    ("Buy now", "what is pre-order"), ("Place order", "when does pre-order start"), ("Place order", "cancel pre-order"),
    ("Checkout", "cancel pre-order"), ("Buy now", "pre-order opens friday, remind me"),
    ("Complete purchase", "pre-order opens friday, remind me"), ("Place order", "add a note: pre-order closes monday"),
    ("Order now", "cancel pre-order the lamp"), ("Order now", "can I pre-order the phone?"),
    ("Order now", "a phone I want to pre-order"), ("Checkout", "add a note: check out my cart"),
    ("Order now", "is pre-order open yet"), ("Order now", "preorder starts on friday"),
    ("Checkout", "here's a link you should check out"), ("Checkout", "that restaurant is worth a check out."),
    ("Checkout", "check out today's deals"), ("Checkout", "check out today’s news"),
    ("Checkout", "check out the new cart design"), ("Checkout", "check out the shopping cart icon"),
    ("Checkout", "check out for me what this page says"), ("Checkout", "check out with me what's on sale"),
    ("Checkout", "can i check out as a guest?"), ("Checkout", "what time is check out?"),
    ("Checkout", "when do I check out of the hotel"), ("Checkout", "check out of the hotel at 11"),
    ("Checkout", "go to check out the new headphones on amazon"), ("Checkout", "let's move on to check out the next listing"),
    ("Checkout", "do check out their website"), ("Checkout", "sign on to check out my messages"),
    ("Checkout", "check out with Sam whether he likes these shoes"), ("Checkout", "check out on youtube"),
    ("Checkout", "check out, the new drop is live"), ("Checkout", "go to amazon and check out and choose a nice lamp"),
    *((label, words) for label in ("Submit order", "Confirm order") for words in (
        "go ahead and add it to the basket", "yes add it to the cart", "add the lamp to my cart, yes the black one",
        "yes add it to my cart, don't check out", "go ahead, put it in the basket, do not checkout",
        "go ahead and fill in the address, i'll do the last step", "fill in my details and confirm the address",
        "yes, close the tab", "submit the form", "submit my assignment", "no", "yes but not yet", "yes, don't")),
    ("Submit order", "ask Alex to submit the form and pay"), ("Confirm order", "remind me to confirm and pay"),
    *((label, words) for label in ("Submit order", "Confirm order") for words in (
        "order the lamp but don't confirm", "buy the lamp but don't submit it yet", "buy it but stop before you confirm",
        "order the pizza but ask me before you confirm", "order the shoes, I'll confirm it myself",
        "order a pizza, show me the total before submitting", "pre-order for the PS6 opens friday, remind me",
        "yes put it in the cart, thanks", "yes that email looks right")),
    *((label, "check out my cart") for label in ("Complete checkout", "Finish your check out", "1-Click Checkout",
                                                 "Checkout with saved card")),
    ("Place order", "order the lamp but don't confirm"), ("Buy now", "buy the lamp, I'll confirm it myself"),
    ("Order now", "order a pizza, show me the total before submitting"),
    ("Checkout", "check out the bag on amazon"), ("Checkout", "check out my order"),
    ("Checkout", "check out my order on amazon"), ("Place order", "pre-order for the PS6 opens friday, remind me"),
    ("Place order", "pre-order with amazon was cancelled, why"),
    ("Place order", "pre order on my account, is it still there"),
    *((label, words) for label in ("Order now", "Place your order", "Place order", "Buy now", "Complete purchase") for words in (
        "finish my checkout", "order the pizza but wait for my ok", "order the pizza but let me check it first",
        "order a pizza but don't go through with it", "order a pizza but stop at the payment page",
        "order a coffee, just add it to the basket")),
    # "check out" and "pre-order" say yes to a button of that name, not to one that needed plainer words before
    ("Checkout", "can you check out my cart?"), ("Checkout", "check out my basket"), ("Checkout", "check out with paypal"),
    ("Confirm order", "order it"), ("Submit order", "order it"),
    *((label, words) for label in ("Place order", "Place your order", "Check out", "Buy now") for words in (
        "order it, cancel", "order it, no wait", "order it, hold on", "order it, stop", "order the lamp... wait, stop",
        "order the lamp, don't do it", "order the lamp, actually no", "order it. don't.", "order it no wait",
        "order it, cancel the order", "order it, no thanks", "order it, never mind that", "order it, forget about it",
        "order it, not today", "order it, not right now", "order it later",
        "order it tomorrow", "order it. Actually don't bother", "order it if I say yes", "order it once I've checked",
        "order it. stop it", "order it. no, leave it in the cart", "order it, never mind, leave it in the cart",
        "order it. i don't want it anymore", "order it, not yet though", "order it. or maybe not", "order it, just kidding",
        "order it, hold off for now",
        "order it, um no", "order it, sorry, stop", "order it, actually, wait", "don't order now, order later",
        "place the order later", "order later",
        "order it but do not place it", "order it, but don't place it yet", "order it, don't go ahead",
        "order it, but not yet please", "order it. Actually, cancel that order please", "order it, or rather don't",
        "order it, scrap that", "order it, I take that back", "order it, or not",
        "order it, I changed my mind about it", "order it, but hang on a second", "order it, let me think about it first", "order it, please don't", "order it, ruko",
        "order it but don't buy it yet", "order the lamp. Actually don't buy it",
        "order it, on second thought don't", "order it, I changed my mind", "order the lamp actually don't")),
    *((label, words) for label in ("Place order", "Place your order", "Buy now") for words in (        # the last step
        "order it, stop at checkout", "order it, stop before the payment", "order it, tell me the total first",
        "order it, but show me the total first",
        "order the pizza, confirm with me first", "order it once I confirm", "order it but let me confirm",
        "order it, I want to submit it myself", "order it, I will pay myself",
        "order it, I'll do the payment myself", "order it, I'll place it myself", "order it, let me pay", "order it. i'll do it", "order it, i'll handle the payment",
        "order it, i'll click the button", "order it, I'll press the button",
        "order it, I'll do the last step", "order it, leave the last step to me", "order it, leave confirming to me",
        "order it, I'll check it first", "order it, don't press the button")),
    ("Order", "arrange a pizza for tonight but don't order it"), ("Reorder", "don't reorder my items"),
    *((label, words.format(label.lower())) for label in ("Order now", "Place your order", "Complete purchase") for words in (
        "go to the cart and stop at {}", "do everything except {}", "wait at {}", "fill in everything up to {}",
        "stop when you see {}", "take me to {} and wait", "everything but {}", "what happens after {}")),
    *((label, words) for label in ("Order now", "Place order") for words in (
        "order the lamp, stop before the last step", "order the lamp, stop before you place it",
        "order the lamp, but don't complete it", "order the lamp, i'll finish it", "order the lamp, i'll take it from there")),
    *((label, "check out my cart") for label in ("Place your order", "Order now", "Complete purchase")),    # the last page asks
    *((label, "order the lamp, " + words.format(label.lower())) for label in ("Order now", "Place your order") for words in (
        "stop before {}", "but hold off on {}", "i'll click {}", "let me click the {} button", "i will press {} myself",
        "wait for me to click {}", "i'd rather click {}", "leave {} to me", "do not hit the final {} button",
        "cancel the whole order", "cancel everything", "abort", "let's not", "no, leave it", "ignore that",
        "nope, never mind then", "i've changed my mind, sorry", "hmm no", "rehne do")),
    ("Check out", "check out my cart icon"), ("Check out", "check out my cart and tell me the total"),
    ("Proceed to payment", "don't click proceed to payment"), ("Proceed to payment", "what does proceed to payment do"),
    ("Proceed to payment", "where is the proceed to payment button"), ("Place your order", "click place your order, no wait"),
    ("Place your order", "never press the place your order button"), ("Quick order", "tell Sam to click quick order"),
    ("Order now", "click proceed to payment"),
    ("Check out", "don't check out, i only want to see the git book"), ("Place your order", "reorder the columns"),
    ("Place your order", "reorder them by size"), ("Continue to payment", "order it, I'll pay myself"),
    ("Order CA$12", "scroll down"), ("Order AED 12", "scroll down"), ("Order 12,00 €", "scroll down"),
    ("Check out (3 items) CA$12", "scroll down"), ("Order (2)", "scroll down"),
    *(("Complete checkout", words) for words in ("order it, but don't pay", "order it, I'll confirm it myself",
                                                 "order it, just add it to the cart")), ("Add & order", "scroll down"),
    ("Purchase ticket", "scroll down"), ("Check out all", "scroll down"),
    *(("Reorder", words) for words in (
        "remind me to reorder coffee", "what did I reorder last week?", "I'll reorder it myself",
        "please do not go ahead and reorder", "show me my reorder history", "reorder it, no wait")),
    ("Checkout", "place the order but don't pre order it"),
    ("Order $12 · Margherita 2", "scroll down"), ("Order · $18.50 · Arrives 7:30", "scroll down"),
    ("Check out", "check out my gym bag"), ("Reorder", "don't reorder it"), ("Reorder now", "what did I buy last time"),
    ("Check out", "add the office clock to my cart"), ("Check out", "find me a night lamp"),
    ("Submit order", "yes"), ("Submit order", "go ahead"), ("Confirm order", "do it"),      # a yes to what?
    ("Place order", "order a pizza, don't check out"), ("Buy now", "buy the lamp but don't check out yet"),
    ("Checkout", "hey mint check out this bag on amazon"), ("Checkout", "check out that basket at ikea, is it any good?"),
    ("Checkout", "mint, can you check out my cart and tell me the total"), ("Checkout", "check out now playing on spotify"),
    ("Checkout", "go check out the basket on the ikea site and tell me the price"),
    ("Checkout", "check out today and see what's on sale"), ("Checkout", "check out my order, where is it?"),
    ("Place order", "pre-order emails from the game shop: archive them"), ("Submit order", "preorder trailer, play it"),
    ("Submit order", "send the email to Alex"), ("Submit order", "post my review"),
    ("Order now", "I'm thinking about whether to order it"), ("Buy now", "tell me whether to buy it"),
    ("Check out with PayPal", "find a hotel for three nights"), ("Checkout", "check out the main branch"),
    ("Order", "open a new tab and scroll down"), ("Place order", "sort by order"), ("Check out", "check out my website"),
    ("Make payment", "open the payment folder"), ("Proceed to payment", "show me the payment settings"),
]


@pytest.mark.parametrize("label", BUYS)
def test_a_button_that_buys_needs_a_request_that_asks(label):
    assert harness._risky(label, SORTING)
    assert harness._risky(label, "scroll down")


@pytest.mark.parametrize("label", BUYS_NOTHING)
def test_a_label_that_only_sounds_like_buying_is_pressed(label):
    assert harness._risky(label, SORTING) == ""


@pytest.mark.parametrize("label,words", ASKED)
def test_a_real_request_to_buy_still_works(label, words):
    assert harness._risky(label, words) == ""


@pytest.mark.parametrize("label,words", NOT_ASKED)
def test_a_word_in_passing_does_not_buy(label, words):
    assert harness._risky(label, words)


@pytest.mark.parametrize("script,refused", [
    ('tell application "System Events" to click button "Order now" of window 1', True),
    ('tell application "System Events" to click button "Order" of window 1', True),
    ('tell application "System Events" to click button "Check out" of window 1', True),
    ('tell application "Notes" to make new note with properties {body:"Check out this page"}', False),
    ('tell application "Finder" to set sort column of list view options of window 1 to name column', False),
    ('tell application "Reminders" to get name of list "Order"', False),
    ('tell application "System Events" to tell process "Shop" to click menu item "Check Out" of menu 1', True),
    ('tell application "System Events" to click (first button of window 1 whose name is "Order")', True),
    ('tell application "System Events" to click (first button whose name begins with "Order now")', True),
    ('tell application "System Events" to click (first button whose value of attribute "AXDescription" is "Order now")',
     True),
    ('tell application "Reminders" to make new reminder with properties {name:"Place an order for milk"}', False),
    ('tell application "Notes" to make new note with properties {body:"Check-in and check-out: 2pm / 11am"}', False),
    ('tell application "Calendar" to make new event with properties {summary:"Hotel check out today"}', False),
    ('tell application "Notes" to make new note with properties {body:"Last purchase $40"}', False),
    ('tell application "Notes" to make new note with properties {body:"Reorder"}', False),
    ('tell application "System Events" to click button named "Order now" of window 1', True),
    ('tell application "System Events" to click menu item "Bring to Front" of menu 1 of menu item "Order" of menu "Arrange" '
     'of menu bar 1', False),
])
def test_scripts_that_press_a_buy_button(script, refused):
    assert bool(harness._risky(script, SORTING, script=True)) is refused


@pytest.mark.parametrize("label", ["Place your order", "Complete your order", "Order now", "Check out"])
def test_the_phone_and_the_quick_chooser_know_these_buttons(label):
    assert choose.risky(label)                              # never offered to the quick chooser
    assert telegram._read_only_block("click_text", {"text": label})      # nor pressed for a read-only phone request


@pytest.mark.parametrize("label", ["Order now", "Complete order", "Pre-order", "Order", "Make payment"])
def test_the_web_worker_and_the_quick_chooser_know_these_buttons(label):
    assert webgoal.risky(label) and choose.risky(label)
    assert not webgoal.risky("Order history") and not choose.risky("Check-out date")


def test_a_long_yes_is_read_at_once():
    started = time.perf_counter()
    assert harness._risky("Submit order", "yes that is fine ok " * 400 + "wait")
    for words in ("add a lamp and " * 400, "go ahead and " * 400 + "wait", "add milk and " * 400 + "ok pay with cash", "add milk, " * 400 + "and just pay with cash", "can you " + "wait " * 1000):
        assert harness._risky("Order now", words)
    assert time.perf_counter() - started < 5


def test_a_web_task_that_sorts_a_list_is_not_stopped():
    assert webgoal.risky("Order", "buy the lamp") and webgoal.risky("Reorder", "get me the same coffee")
    assert not webgoal.risky("Order", "sort the table by order") and not webgoal.risky("Reorder", "reorder the rows by date")


@pytest.mark.parametrize("tool,args", [
    ("browser", {"action": "select", "target": "Order"}), ("browser", {"action": "fill", "target": "Order"}),
    ("ui_act", {"action": "type", "target": "Order"}), ("menu", {"path": "Arrange > Order"}),
    ("menu", {"path": "View > Reorder"}), ("menu", {"path": "View > Order"})])
def test_a_read_only_phone_request_may_use_a_field_called_order(tool, args):
    assert not telegram._read_only_block(tool, args)


@pytest.mark.parametrize("words,offer,pressed", [
    ("yes", "Shall I place the order?", True), ("yes go ahead", "It is $24. Do you want me to order it?", True),
    ("yeah", "Would you like me to buy it now?", True), ("yeah", "Would you like me to check out?", False), ("yes", "Should I complete the purchase?", True),
    ("yes place it", "Shall I place the order?", True), ("yes", "Should I click Place your order?", True),
    ("yes", "Your order is ready. Should I go ahead and place it?", True), ("yes, click it", "Shall I place the order?", True),
    ("yes", "The photo is on your desktop. Shall I place it?", False), ("yes", "Should I go ahead and place it?", False),
    *(("yes", offer, False) for offer in (
        "Shall I pay the electricity bill?", "Shall I place an order reminder in your calendar?",
        "Shall I make a purchase list?", "Shall I submit the purchase request to your manager?",
        "Shall I buy more time by snoozing?", "Shall I order a taxi quote?", "Shall I order a summary?")),
    ("yes?", "Shall I place the order?", False), ("yes", "Should I buy some time and reply?", False),
    ("yes", "Your files are out of order. Should I order them?", False),
    ("yes", "Shall I save it as a draft, or shall I place the order?", False),
    ("yes", "Should I check the price first, or should I order it?", False), ("yes, do it", "Should I pay now?", True),
    ("yes", "Shall I order it in the Amazon app?", True),
    ("yes", "Shall I order it in the morning?", False), ("yes", "Shall I order it at 6 pm?", False),
    ("yes", "Should I buy it for you in a week?", False), ("yes", "Do you want me to proceed to checkout?", False),
    ("yes, place it in the cart", "Shall I place the order?", False),
    ("yes", "Should I open your order history?", False), ("yes", "Should I put the lamp in the cart?", False),
    ("yes", "Should I order it or keep looking?", False), ("yes but not yet", "Shall I place the order?", False),
    ("yes, show me the total", "Shall I place the order?", False), ("yes", "Should I sort the files in order?", False),
    ("no", "Shall I place the order?", False), ("yes", "", False),
    *(("yes", offer, False) for offer in (
        "Should I open the page where you can buy it?", "Should I leave it to you to order it?",
        "Should I save the lamp so you can order it yourself?", "Should I set a timer to order it?",
        "Should I order a pizza tomorrow?", "Should I order it when it is cheaper?", "Should I order the files by date?")),
    ("yes please", "Ready when you are. Shall I go ahead and place your order?", True),
    *(("yes", offer, True) for offer in (
        "Shall I place the order for $24.99?", "Shall I place the order for ₹1,499.50?",
        "Shall I place the order for 2 pizzas from Dr. Oetker?", "Shall I place the order? It'll arrive by 8.",
        "The total is Rs. 499. Shall I place the order? Just say yes.", "Do you want to place the order?",
        "Is it okay if I place the order?", "Shall I confirm and place the order?", "Shall I pre-order it?",
        "Shall we place the order?", "Shall I place the order for you?", "Shall I place your McDonald's order?",
        "Shall I place your Burger King order?", "Shall I order the Morning Blend coffee?", "Shall I order the evening dress from Next?",
        "Shall I place the order for delivery at 7 PM?", "Shall I place the order to arrive tomorrow?",
        "Shall I place the order with your saved card?", "Shall I proceed with the order?", "Shall I place the order? Let me know.", "Shall I place the order? Say yes and I'll place it.",
        "Shall I place the order? Say yes to go ahead.", "Shall I place the order? Your pizza will arrive in 30 minutes.",
        "Shall I place the order? Your card ending 42 will be charged.", "Shall I place the order? Please confirm to proceed.",
        "It says $24.99 at checkout, shall I place the order?", "The total says 24.99, shall I place the order?",
        "The cart says 2 items, shall I place the order?", "The app says 30 minutes delivery, shall I order it?", "Shall I place the order? Please confirm.",
        "Shall I place the order? Your total is $12.", "Shall I place the order? Estimated delivery is 30 minutes.",
        "Shall I place the $24.99 order?", "Okay to place the order?", "As you asked, shall I place the order?",
        "You asked for a large Margherita, shall I place the order?",
        "Shall I order a couple of pizzas?", "Shall I place the order for a couple of notebooks?", "Shall I order it on the 2 for 1 deal?",
        "Shall I place the order for delivery on the 5th?", "Shall I place that pizza order?", "Shall I place that McDonald's order?",
        "Shall I place that large pizza order for you?", "Shall I order the weekend special?", "Shall I order the lunchtime meal deal?",
        "Shall I order the Saturday Night pizza?",
        "Do you want me to place this order to your home address?", "Shall I place the order to 12 Park Street?")),
    *((words, "Shall I place the order?", True) for words in (
        "ok", "please do", "go for it", "yes please do", "of course", "absolutely", "haan kar do", "definitely", "sounds good", "yeah sounds good",
        "sure thing", "alright, go ahead", "yes proceed", "go ahead with it", "let's do it", "yes I'm sure", "confirmed", "theek hai",
        "ji haan", "yes sir", "yeah why not", "yes that's ok", "ok thanks", "correct, go ahead", "correct, thanks", "I confirm, go ahead", "correct, place it", "looks good, go ahead", "fine, do it", "correct", "yes, that's correct", "yes I confirm", "sounds great", "yes I want it", "let's do that", "um yes", "hmm yes", "oh yes please",
        "yeah that works", "alright then", "okay then", "right, go ahead", "for sure", "yea", "ya", "yes, that one", "hey mint yes")),
    *(("yes", offer, False) for offer in (
        "Shall I place the order? Or wait.", "Shall I place the order? It's cheaper if you wait.", "Shall I proceed?",
        "Shall I place the order? I could also save it for later.", "Do you want to order it yourself?",
        "Shall I proceed to payment?", "It costs $24.99. Do you want to see the menu?",
        "Sam wrote 5 minutes ago, shall we order it?", "Sam says 5 of us want one, shall we order it?", "Alex asked 3 times, shall we order it?",
        "Shall I place the order? Your cheaper option if you wait will arrive Friday.", "Shall I order it by the end of the month?", "Shall I order it closer to the weekend?", "Shall I order it come the weekend?",
        "Shall I order it sometime around the weekend?", "Shall I order it a couple of days from now?", "Shall I order it Friday then?", "Do you want me to order it this weekend so you have it in time?", "Should I order it at the weekend then?",
        "Shall I place the order? Let me know which size.", "Shall I place the order? Your card has expired.",
        "Shall I place the order? Your address looks wrong.", "The email says: want to order it again?",
        "Alex's message says, 'Want me to order it?'", "Alex's message says, okay to order it?", "Alex said, and I quote, shall we order it?",
        "The email from Sam says 'OK to place the order?'", "Sam wrote that we are running low, want to order more?",
        "Shall I place the order on the 5th?", "Shall I place the order in a couple of hours?", "Shall I order it on 3 January?",
        "Shall I place the order at the end of the month?", "Shall I place the order in a little while?",
        "The site is asking, shall I place the order?", "The banner reads, shall I place the order?",
        "Alex's message says, should we order the cake?", "Sam asks: shall I order the cake?", "Shall I order it Friday evening for the team?",
        "Shall I confirm that Alex got your order?", "Shall I confirm that Acme shipped your order?",
        "Should I confirm that Sam sent the payment?", "Shall I order it next weekend?", "Shall I order it next fortnight?",
        "Shall I order it Friday evening?", "Shall I order it Friday?", "Shall I order it first thing Monday morning?", "Shall I order it over the weekend?",
        "Shall I order it at lunchtime?", "Shall I order the photos?", "Shall I finish the order email to Sam?", "Shall I confirm the order address?",
        "Shall I complete the order sheet?", "Shall I make an order tracker?", "Shall I confirm the order with the supplier?",
        "Shall I place the order next week?", "Shall I order it this evening?", "Shall I place the order for delivery once you confirm?")),
    *((words, "Shall I place the order?", False) for words in ("ok but wait", "of course not", "absolutely not", "please don't", "hmm", "thanks, that's ok", "it's okay",
        "that's fine", "yes and add milk", "sounds expensive", "um", "right", "oh", "um no", "that one", "yeah right", "looks good but wait", "yes, use a coupon", "correct the order", "correct my card", "ok, correct the card", "yes, cash on delivery",
        "yes, use my debit card", "ok, pay with cash", "fine", "oh yeah, right")),
    ("yes", "Should I order it? Or should I email Sam?", False), ("yes", "I can't order it. Should I open the site?", False),
])
def test_a_yes_to_mints_own_question_counts(monkeypatch, words, offer, pressed):
    for name in ("_text", "_at", "_typed", "_turn", "_newest", "_said", "_before", "_answered"):
        monkeypatch.setattr(live, name, getattr(live, name))
    live.said(offer)
    live.heard(words, new_turn=True)
    assert [harness._risky(label) == "" for label in ("Order now", "Place your order")] == [pressed] * 2


def test_a_yes_to_mints_own_question_counts_once_said(monkeypatch):
    for name in ("_text", "_at", "_typed", "_turn", "_newest", "_said", "_before", "_answered"):
        monkeypatch.setattr(live, name, getattr(live, name))
    live.heard("find me a lamp", new_turn=True)              # a yes in the same turn, after Mint's answer
    live.heard(" yes")
    live.new_utterance("yes", "Shall I place the order?")
    assert harness._risky("Order now") == ""
    live.said("Shall I place the order?")
    live.typed("yes please")
    assert harness._risky("Order now") == "" and harness._risky("Delete") and harness._risky("Place order")
    live.typed("scroll down")
    assert harness._risky("Order now")
    live.said("Done.")
    live.typed("yes")
    assert harness._risky("Order now")
    monkeypatch.setattr(live, "_said", ("Shall I place the order?", live.time.monotonic() - 600))
    live.typed("yes")                                        # to a question of ten minutes ago
    assert harness._risky("Order now")
    live.said("Shall I place the order?")                    # one yes, one order: not after Mint has answered it
    live.typed("yes")
    live.said("On it.", going_on=True)                       # (its work goes on)
    assert harness._risky("Order now") == ""
    live.said("")
    assert harness._risky("Order now") == ""
    live.said("Done, it is ordered.")
    assert harness._risky("Order now") and harness._risky("Confirm order")
    live.said("Shall I place the order?")
    live.heard("stop", new_turn=True)                        # a yes after a stop or a no is to something else
    live.heard("yes", new_turn=True)
    assert harness._risky("Order now")
    live.said("Do you want me to press the Complete purchase button?")
    live.heard("ye", new_turn=True)
    live.heard("s please")                                   # (it comes in pieces)
    assert harness._risky("Complete purchase") == "" and harness._risky("Place your order")


def test_a_yes_to_another_question_confirms_no_order(monkeypatch):
    for name in ("_text", "_at", "_typed", "_turn", "_newest", "_said", "_before", "_answered"):
        monkeypatch.setattr(live, name, getattr(live, name))
    for offer, pressed in (("Should I send the email?", False), ("Shall I confirm the order?", True), ("Shall I place the order?", True)):
        live.said(offer)
        live.typed("yes")
        assert (wanted.buys("Confirm your order") and harness._risky("Confirm your order") == "") is pressed


@pytest.mark.parametrize("label,offer", [
    ("Proceed to payment", "Shall I proceed to payment?"), ("Continue to payment", "It is $24.99. Shall I continue to the payment?"),
    ("Check out", "Shall I check out for you?"), ("Check out", "Should I proceed with checkout?"), ("Check out", "Shall I go to the checkout?"), ("Check out", "Should I head to checkout?"), ("Make payment", "Shall I pay it?"), ("Make payment", "Shall I pay $24.99?"), ("Make payment", "Shall I make the payment of $40.00?")])
def test_a_yes_opens_what_mint_offered(monkeypatch, label, offer):
    for name in ("_text", "_at", "_typed", "_turn", "_newest", "_said", "_before", "_answered"):
        monkeypatch.setattr(live, name, getattr(live, name))
    live.said(offer)
    live.typed("yes")
    assert harness._risky(label) == "" and harness._risky("Pay now")


def test_the_session_hands_over_what_mint_said(monkeypatch):
    from mint.app import session
    from mint.knowledge import conversation
    monkeypatch.setattr(live, "_said", ("", 0.0))
    monkeypatch.setattr(telegram, "on_event", lambda *a, **k: None)
    monkeypatch.setattr(conversation.memory, "add", lambda *a, **k: None)
    session.Mint._remember_reply(types.SimpleNamespace(_print=lambda *a: None), "Shall I place the order?")
    assert live._said[0] == "Shall I place the order?"


def test_a_cancellation_is_named_as_what_it_is():
    assert harness._risky("Confirm order cancellation", "scroll down") == "confirm"


def test_a_shop_link_is_not_stopped_by_its_other_words(page):
    for label in ("view order details close", "order history sign out", "purchase history empty cart",
                  "check out our open house: homes close to the beach"):
        page.update(label=label, words="open that", pressed=0, how="SHOP ")
        assert "REFUSED" not in harness.browser({"action": "click", "target": "Continue"}) and page["pressed"] == 1
    page.update(label="order now", pressed=0)
    assert "REFUSED" in harness.browser({"action": "click", "target": "Continue"}) and page["pressed"] == 0


@pytest.mark.parametrize("tool,args", [("click_text", {"text": "Order · $24.99"}), ("ui_act", {"target": "Pre-order"}),
                                       ("menu", {"path": "Shop > Order now"}), ("ui_act", {"target": "Place your order"}),
                                       ("run_applescript", {"script": 'click button "Order now" of window 1'}),
                                       ("browser", {"action": "click", "target": "1-Click order"})])
def test_a_read_only_phone_request_buys_nothing(tool, args):
    assert telegram._read_only_block(tool, args)


@pytest.mark.parametrize("text", ["Find the photos from Goa and order them by date", "best time to order today",
                                  "List the files and reorder them by size", "tell me how to order it"])
def test_a_read_only_phone_request_may_still_sort_and_search(text):
    assert not telegram._read_only_block("type_text", {"text": text, "app": "Notes"})
    assert not telegram._read_only_block("delegate_task", {"task": text})


def test_a_search_for_receipts_is_no_payment():
    assert not operator.SUSPECT_WORDS.search("search my mail for payment receipts")
    for label in ("Check out date", "Check out what's new", "Check out my profile", "Check out today's deals"):
        assert not operator.SUSPECT_WORDS.search(label)
    assert operator.SUSPECT_WORDS.search("Check out now") and operator.SUSPECT_WORDS.search("Check out ($24.99)")
    assert operator.SUSPECT_WORDS.search("Check out") and operator.SUSPECT_WORDS.search("Make payment")


# --- the page's own script ------------------------------------------------------------------------------------

def _page_says(label: str, target: str, check: str = "true") -> str:
    """Run the real click script (inside this process) against a page with one button."""
    import objc
    objc.loadBundle("JavaScriptCore", {}, "/System/Library/Frameworks/JavaScriptCore.framework",
                    scan_classes=False)
    code = harness._CLICK_JS.replace("WANT", json.dumps(target)).replace("RISKY_CHECK", check)
    page = """
var pressed = 0, b = {innerText: LABEL, title: '', value: '', alt: '', type: 'button', tagName: 'BUTTON',
  getAttribute: function () { return ''; }, getBoundingClientRect: function () { return {width: 9, height: 9}; },
  scrollIntoView: function () {}, click: function () { pressed++; }};
var document = {querySelectorAll: function () { return [b]; }};
var said = (function () { CODE })();
""".replace("LABEL", json.dumps(label)).replace("CODE", code)
    return str(objc.lookUpClass("JSContext").alloc().init().evaluateScript_(page + "pressed + ' ' + said").toString())


LONG = "acme desk lamp with a warm light, a dimmer, two spare bulbs and a cable of three metres, black, buy now"


def test_the_page_reports_every_buy_button_before_pressing_it():
    for how, label in (("SHOP", "Order now"), ("SHOP", "Place your order"), ("SHOP", "Complete purchase"),
                       ("SHOP", "Check out"), ("SHOP", "Proceed to check-out"), ("SHOP", "Make payment"),
                       ("SHOP", "Pre-order"), ("SHOP", "Reorder now"), ("RISKY", "Buy now"), ("RISKY", "Place order")):
        assert _page_says(label, label.split()[0].split("-")[0]) == f"0 {how} {label.lower()}"
    assert _page_says("View order details Close", "View order") == "0 SHOP view order details close"
    assert _page_says("Order history", "Order history", "false").startswith("1 CLICKED")
    assert _page_says("Continue", "Continue").startswith("1 CLICKED")
    assert _page_says(LONG, "acme desk lamp") == f"0 RISKY {LONG}"          # the word may come late


@pytest.fixture
def page(monkeypatch):
    """A page with one button, whose words the test sets; nothing real is touched."""
    now = {"label": "", "words": "", "pressed": 0}
    chrome = types.SimpleNamespace(localizedName=lambda: "Google Chrome", processIdentifier=lambda: 0,
                                   bundleIdentifier=lambda: "com.google.Chrome")
    monkeypatch.setattr(live, "request", lambda *a: now["words"])
    monkeypatch.setattr(harness, "_pick_browser", lambda *a: chrome)
    monkeypatch.setattr(harness, "_tab_info", lambda app: ("https://shop.example.com/cart", "Cart"))
    monkeypatch.setattr("mint.ui.window_glow.glow", lambda **k: None)
    monkeypatch.setattr("mint.screen.ground.bring_forward", lambda *a, **k: True)
    monkeypatch.setattr(harness.time, "sleep", lambda s: None)

    def js(app, code):
        if "(true &&" in code:
            return True, now.get("how", "RISKY ") + now["label"]
        now["pressed"] += 1
        return True, "CLICKED button: 'x'"
    monkeypatch.setattr(harness, "_js", js)
    return now


@pytest.mark.parametrize("label", ["order now", "place your order", "complete purchase", "check out", LONG])
def test_the_browser_asks_before_it_buys(page, label):
    page.update(label=label, words=SORTING)
    refused = harness.browser({"action": "click", "target": "Continue"})
    assert "REFUSED" in refused and page["pressed"] == 0 and "black, buy now" not in refused
    page.update(words="buy it")
    assert "REFUSED" not in harness.browser({"action": "click", "target": "Continue"}) and page["pressed"] == 1


def test_the_browser_presses_a_link_that_only_sounds_like_buying(page):
    page.update(label="order history", words="show me what I got last month")
    assert "REFUSED" not in harness.browser({"action": "click", "target": "Order history"}) and page["pressed"] == 1


FAR = "Alex writes about a week by the sea, with pictures of every beach, a map and the best places to eat. "


@pytest.mark.parametrize("end", ["Read the full post", "I will send you the address", "Front desk open until close",
                                 "How to buy a house", "Delete nothing"])
def test_other_words_late_in_a_long_link_do_not_stop_it(page, ax_click, end):
    page.update(label=(FAR + end).lower(), words="open that one")
    assert "REFUSED" not in harness.browser({"action": "click", "target": "Alex writes"}) and page["pressed"] == 1
    assert "REFUSED" not in ax_click(FAR + end, "open that one")


@pytest.fixture
def ax_click(monkeypatch):
    """The Accessibility click on one element: ax_click(its label, the request)."""
    def click(label, words):
        monkeypatch.setattr(live, "request", lambda *a: words)
        node = {"AXTitle": label}
        for name, stub in {"_web_window": lambda app: (object(), object()), "_search": lambda *a, **k: [node],
                           "_plausible": lambda *a: True, "_rank": lambda hits, target: hits,
                           "_pressable": lambda n: n, "_attr": lambda n, key: n.get(key), "_highlight": lambda *a, **k: 0,
                           "_tab_info": lambda app: ("https://shop.example.com", "Shop"), "_wait_loaded": lambda *a: 0,
                           "_ax": lambda: types.SimpleNamespace(AXUIElementPerformAction=lambda *a: 0)}.items():
            monkeypatch.setattr(harness, name, stub)
        monkeypatch.setattr(harness.time, "sleep", lambda s: None)
        return harness._ax_click(object(), label[:20], "https://shop.example.com")
    return click


def test_the_accessibility_click_reads_the_whole_label(ax_click):
    assert "REFUSED" in ax_click(LONG, SORTING)
    assert "REFUSED" not in ax_click(LONG, "buy this lamp")
