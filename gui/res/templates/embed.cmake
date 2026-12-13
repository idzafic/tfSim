# cmake -DIN=<template.xml> -DHIN=<DefaultNetwork.h.in> -DOUT=<DefaultNetwork.h> -P embed.cmake
file(READ ${IN} TFSIM_DEFAULT_NETWORK)
configure_file(${HIN} ${OUT} @ONLY)
