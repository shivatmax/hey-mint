// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Every widget there is. A new one is a class (Card) and a line here.

import AppKit

@MainActor
extension Kind {
    static let groups = ["Time", "Your day", "Outside", "This Mac", "For fun"]
    private static let north = [("north", "The north"), ("south", "The south")], onOff = [("off", "No"), ("on", "Yes")]
    private static let hours = Option(key: "hours", title: "Hours", sort: .choice([("auto", "Like the Mac"), ("12", "12 hours"), ("24", "24 hours")]), usual: "auto")

    static let all: [Kind] = [
        Kind("clock", "Clock", "Click it for another shape", "Time", "clock.fill", [.small, .medium, .large], .first, ClockCard.self, [
            Option(key: "look", title: "Look", sort: .choice(ClockCard.looks), usual: "analog"),
            Option(key: "shape", title: "Shape", sort: .choice(ClockCard.shapes), usual: "cookie9"),
            Option(key: "seconds", title: "Seconds", sort: .choice(onOff), usual: "off"),
            Option(key: "date", title: "Date", sort: .choice(onOff), usual: "on"), hours]),
        Kind("world", "World clock", "The time in other cities", "Time", "globe", [.medium, .small, .large], .second, WorldCard.self, [
            Option(key: "zones", title: "Cities", sort: .cities, usual: WorldCard.usual), hours]),
        Kind("month", "Calendar", "The month and what is on", "Time", "calendar", [.large, .medium, .small], .plain, MonthCard.self, [
            Option(key: "mark", title: "Today", sort: .choice([("card", "In the widget's colour"), ("red", "Red")]), usual: "card"),
            Option(key: "first", title: "Weeks start on", sort: .choice([("auto", "Like the Mac"), ("2", "Monday"), ("1", "Sunday"), ("7", "Saturday")]), usual: "auto"),
            Option(key: "dots", title: "Dots under the days", sort: .choice(onOff), usual: "on")]),
        Kind("countdown", "Countdown", "Days until something", "Time", "hourglass", [.small, .medium], .second, DaysCard.self, [
            Option(key: "title", title: "Name", sort: .text("Holiday"), usual: ""), Option(key: "date", title: "Day", sort: .date, usual: "", must: true),
            Option(key: "yearly", title: "Every year", sort: .choice(onOff), usual: "off")]),
        Kind("since", "Days since", "Days since something", "Time", "flag.fill", [.small, .medium], .third, DaysCard.self, [
            Option(key: "title", title: "Name", sort: .text("Moved in"), usual: ""), Option(key: "date", title: "Day", sort: .date, usual: "", must: true)]),
        Kind("year", "Year progress", "How much of it is gone", "Time", "chart.bar.fill", [.medium, .small], .first, YearCard.self, [
            Option(key: "span", title: "Show", sort: .choice(YearCard.spans), usual: "year")]),

        Kind("agenda", "Up next", "Your next events", "Your day", "calendar", [.medium, .small, .large], .plain, AgendaCard.self, [
            Option(key: "ahead", title: "Look ahead", sort: .amount([1, 3, 7, 14], "days"), usual: "14"),
            Option(key: "whole", title: "All-day events", sort: .choice(onOff), usual: "on")]),
        Kind("todo", "To do", "A short list to tick off", "Your day", "checkmark", [.large, .medium, .small], .plain, TodoCard.self, [
            Option(key: "title", title: "Name", sort: .text("To do"), usual: ""),
            Option(key: "done", title: "What is done", sort: .choice([("end", "At the end"), ("hide", "Hidden")]), usual: "end")], holds: true),
        Kind("note", "Note", "Write on your desktop", "Your day", "note.text", [.small, .medium, .large], .third, NoteCard.self, [
            Option(key: "letters", title: "Size of the letters", sort: .choice([("small", "Small"), ("normal", "Normal"), ("big", "Big")]), usual: "normal")], holds: true),
        Kind("habit", "Habit", "One thing, every day", "Your day", "leaf.fill", [.small, .medium, .large], .first, HabitCard.self, [
            Option(key: "name", title: "What", sort: .text("Read a book"), usual: "", must: true)], holds: true),
        Kind("timer", "Focus timer", "Work a while, then rest", "Your day", "timer", [.medium, .small], .second, TimerCard.self, [
            Option(key: "minutes", title: "Focus", sort: .amount([10, 15, 20, 25, 30, 45, 60, 90], "minutes"), usual: "25"),
            Option(key: "rest", title: "Break", sort: .amount([3, 5, 10, 15, 20], "minutes"), usual: "5"),
            Option(key: "goes", title: "The break starts by itself", sort: .choice(onOff), usual: "off"),
            Option(key: "sound", title: "Sound at the end", sort: .choice(onOff), usual: "on")], always: true),
        Kind("birthdays", "Birthdays", "From your contacts", "Your day", "birthday.cake.fill", [.medium, .small, .large], .third, BirthdayCard.self),

        Kind("weather", "Weather", "Now and the next days", "Outside", "cloud.sun.fill", [.medium, .small, .large], .first, WeatherCard.self, [
            Option(key: "city", title: "City", sort: .city, usual: "", must: true),
            Option(key: "unit", title: "Degrees", sort: .choice([("auto", "Like the Mac"), ("c", "Celsius"), ("f", "Fahrenheit")]), usual: "auto"),
            Option(key: "line", title: "Third line", sort: .choice([("range", "High and low"), ("feels", "Feels like"), ("wind", "Wind")]), usual: "range")]),
        Kind("history", "On this day", "What happened, from Wikipedia", "Outside", "clock.arrow.circlepath", [.medium, .large], .second, HistoryCard.self),
        Kind("moon", "Moon", "Its shape tonight", "Outside", "moon.fill", [.small, .medium], .third, MoonCard.self, [
            Option(key: "from", title: "Seen from", sort: .choice(north), usual: "north")]),

        Kind("battery", "Battery", "How long it lasts", "This Mac", "battery.100percent", [.small, .medium], .first, BatteryCard.self),
        Kind("storage", "Storage", "How much room is left", "This Mac", "internaldrive.fill", [.small, .medium], .second, StorageCard.self),
        Kind("internet", "Internet use", "Today and this week", "This Mac", "arrow.up.arrow.down", [.medium, .small], .third, InternetCard.self, [
            Option(key: "span", title: "Count", sort: .choice(InternetCard.spans), usual: "day")], always: true),
        Kind("load", "Processor & memory", "How busy your Mac is", "This Mac", "cpu", [.medium, .small], .plain, LoadCard.self),

        Kind("calculator", "Calculator", "Click it, then type", "For fun", "plus.forwardslash.minus", [.large, .small], .plain, CalculatorCard.self),
        Kind("photo", "Photo", "One of yours, in a soft shape", "For fun", "photo.fill", [.small, .medium, .large], .second, PhotoCard.self, [
            Option(key: "file", title: "Picture", sort: .picture, usual: "", must: true),
            Option(key: "shape", title: "Shape", sort: .choice([("card", "Card")] + ClockCard.shapes.filter { $0.0 != "circle" } + [("circle", "Circle")]), usual: "card")]),
        Kind("ball", "Magic ball", "Ask it anything", "For fun", "8.circle.fill", [.small, .large], .first, BallCard.self)]

    static func of(_ key: String) -> Kind? { all.first { $0.key == key } }
}
