Function CleanField(S : String) : String;
Begin
    Result := StringReplace(S, '|', '/', rfReplaceAll);
    Result := StringReplace(Result, #13, ' ', rfReplaceAll);
    Result := StringReplace(Result, #10, ' ', rfReplaceAll);
End;

Procedure ExportProject;
Var
    Workspace : IWorkspace;
    Project : IProject;
    NativeDoc, FlatDoc : IDocument;
    Comp : IComponent;
    Param : IParameter;
    Net : INet;
    NetPin : INetItem;
    CompPin : INetItem;
    Violation : IViolation;
    Inputs, OutLines, TraceLog, FailLines : TStringList;
    Requested, LevelText, FpText, SrcLibText, DescText : String;
    I, J, K, L, PinCnt : Integer;
    Ok, Found : Boolean;
    Cancelled : LongBool;
    ServerDoc : IServerDocument;
Begin
    TraceLog := TStringList.Create;
    TraceLog.Add('START');
    TraceLog.SaveToFile('__TRACE__');

    Inputs := TStringList.Create;
    Try
        Try
            Inputs.LoadFromFile('__INPUTS__');
            Requested := Inputs.Strings(0);
            TraceLog.Add('REQUESTED=' + Requested);
            TraceLog.SaveToFile('__TRACE__');

            Workspace := GetWorkspace;
            If Workspace = Nil Then
            Begin
                FailLines := TStringList.Create;
                FailLines.Add('Failed=GetWorkspace returned Nil');
                FailLines.SaveToFile('__STATUS__');
                FailLines.Free;
                Exit;
            End;
            Workspace.DM_OpenProject(Requested, True);
            TraceLog.Add('OPEN_PROJECT_DONE count=' + IntToStr(Workspace.DM_ProjectCount));
            TraceLog.SaveToFile('__TRACE__');

            Found := False;
            For I := 0 To Workspace.DM_ProjectCount - 1 Do
            Begin
                Project := Workspace.DM_Projects(I);
                If UpperCase(Project.DM_ProjectFullPath) = UpperCase(Requested) Then
                Begin
                    Found := True;
                    TraceLog.Add('PROJECT_MATCHED=' + Project.DM_ProjectFullPath);
                    TraceLog.SaveToFile('__TRACE__');

                    For J := 1 To Inputs.Count - 1 Do
                    Begin
                        TraceLog.Add('OPEN_DOC=' + Inputs.Strings(J));
                        ServerDoc := Client.OpenDocument('SCH', Inputs.Strings(J));
                        If ServerDoc <> Nil Then Client.ShowDocument(ServerDoc);
                    End;
                    TraceLog.SaveToFile('__TRACE__');

                    Project.DM_SetAsCurrentProject;
                    Cancelled := False;
                    TraceLog.Add('COMPILE_BEGIN');
                    TraceLog.SaveToFile('__TRACE__');
                    Ok := Project.DM_CompileEx(True, Cancelled);
                    TraceLog.Add('COMPILE_DONE docs=' + IntToStr(Project.DM_LogicalDocumentCount));
                    TraceLog.SaveToFile('__TRACE__');

                    OutLines := TStringList.Create;
                    Try
                        OutLines.Add('META|PROJECT|' + CleanField(Project.DM_ProjectFullPath));
                        If Ok Then OutLines.Add('META|COMPILE|True')
                        Else OutLines.Add('META|COMPILE|False');
                        If Cancelled Then OutLines.Add('META|CANCELLED|True')
                        Else OutLines.Add('META|CANCELLED|False');
                        OutLines.Add('META|DOC_COUNT|' + IntToStr(Project.DM_LogicalDocumentCount));

                        For J := 0 To Project.DM_LogicalDocumentCount - 1 Do
                        Begin
                            NativeDoc := Project.DM_LogicalDocuments(J);
                            If NativeDoc = Nil Then Continue;
                            If UpperCase(NativeDoc.DM_DocumentKind) <> 'SCH' Then Continue;
                            TraceLog.Add('DOC_BEGIN=' + NativeDoc.DM_FileName + ' comps=' + IntToStr(NativeDoc.DM_ComponentCount) + ' nets=' + IntToStr(NativeDoc.DM_NetCount));
                            TraceLog.SaveToFile('__TRACE__');
                            OutLines.Add('DOC|' + IntToStr(J) + '|' + CleanField(NativeDoc.DM_FullPath) + '|' + CleanField(NativeDoc.DM_FileName));

                            For K := 0 To NativeDoc.DM_ComponentCount - 1 Do
                            Begin
                                Comp := NativeDoc.DM_Components(K);
                                If Comp = Nil Then Continue;
                                FpText := '';
                                SrcLibText := '';
                                DescText := '';
                                Try FpText := Comp.DM_Footprint; Except End;
                                Try SrcLibText := Comp.DM_SourceLibraryName; Except End;
                                Try DescText := Comp.DM_Description; Except End;
                                OutLines.Add(
                                    'COMP|' + CleanField(NativeDoc.DM_FileName) + '|' +
                                    CleanField(Comp.DM_PhysicalDesignator) + '|' +
                                    CleanField(Comp.DM_LibraryReference) + '|' +
                                    CleanField(FpText) + '|' +
                                    CleanField(SrcLibText) + '|' +
                                    CleanField(DescText)
                                );
                                For L := 0 To Comp.DM_ParameterCount - 1 Do
                                Begin
                                    Param := Comp.DM_Parameters(L);
                                    If Param = Nil Then Continue;
                                    OutLines.Add(
                                        'PARAM|' + CleanField(NativeDoc.DM_FileName) + '|' +
                                        CleanField(Comp.DM_PhysicalDesignator) + '|' +
                                        CleanField(Param.DM_Name) + '|' +
                                        CleanField(Param.DM_Value)
                                    );
                                End;
                                PinCnt := 0;
                                Try PinCnt := Comp.DM_PinCount; Except End;
                                For L := 0 To PinCnt - 1 Do
                                Begin
                                    CompPin := Nil;
                                    Try CompPin := Comp.DM_Pins(L); Except End;
                                    If CompPin = Nil Then Continue;
                                    OutLines.Add(
                                        'PIN|' + CleanField(NativeDoc.DM_FileName) + '|' +
                                        CleanField(Comp.DM_PhysicalDesignator) + '|' +
                                        CleanField(CompPin.DM_PinNumber) + '|' +
                                        CleanField(CompPin.DM_PinName) + '|4|'
                                    );
                                End;
                            End;

                            TraceLog.Add('NETS_BEGIN=' + NativeDoc.DM_FileName);
                            TraceLog.SaveToFile('__TRACE__');
                        End;

                        FlatDoc := Project.DM_DocumentFlattened;
                        If (FlatDoc <> Nil) And (FlatDoc.DM_NetCount > 0) Then
                        Begin
                            OutLines.Add('META|FLATTENED|True');
                            OutLines.Add('META|FLAT_NET_COUNT|' + IntToStr(FlatDoc.DM_NetCount));
                            TraceLog.Add('FLAT_NETS_BEGIN=' + IntToStr(FlatDoc.DM_NetCount));
                            TraceLog.SaveToFile('__TRACE__');
                            For K := 0 To FlatDoc.DM_NetCount - 1 Do
                            Begin
                                Net := FlatDoc.DM_Nets(K);
                                If Net = Nil Then Continue;
                                For L := 0 To Net.DM_PinCount - 1 Do
                                Begin
                                    NetPin := Net.DM_Pins(L);
                                    If NetPin = Nil Then Continue;
                                    OutLines.Add(
                                        'NETPIN|FLAT|' +
                                        CleanField(Net.DM_NetName) + '|' +
                                        CleanField(NetPin.DM_PhysicalPartDesignator) + '|' +
                                        CleanField(NetPin.DM_PinNumber) + '|' +
                                        CleanField(NetPin.DM_PinName)
                                    );
                                End;
                            End;
                        End
                        Else
                        Begin
                            OutLines.Add('META|FLATTENED|False');
                            For J := 0 To Project.DM_LogicalDocumentCount - 1 Do
                            Begin
                                NativeDoc := Project.DM_LogicalDocuments(J);
                                If NativeDoc = Nil Then Continue;
                                If UpperCase(NativeDoc.DM_DocumentKind) <> 'SCH' Then Continue;
                                For K := 0 To NativeDoc.DM_NetCount - 1 Do
                                Begin
                                    Net := NativeDoc.DM_Nets(K);
                                    If Net = Nil Then Continue;
                                    For L := 0 To Net.DM_PinCount - 1 Do
                                    Begin
                                        NetPin := Net.DM_Pins(L);
                                        If NetPin = Nil Then Continue;
                                        OutLines.Add(
                                            'NETPIN|' + CleanField(NativeDoc.DM_FileName) + '|' +
                                            CleanField(Net.DM_NetName) + '|' +
                                            CleanField(NetPin.DM_PhysicalPartDesignator) + '|' +
                                            CleanField(NetPin.DM_PinNumber) + '|' +
                                            CleanField(NetPin.DM_PinName)
                                        );
                                    End;
                                End;
                            End;
                        End;

                        TraceLog.Add('VIOLATIONS_BEGIN=' + IntToStr(Project.DM_ViolationCount));
                        TraceLog.SaveToFile('__TRACE__');
                        For J := 0 To Project.DM_ViolationCount - 1 Do
                        Begin
                            Violation := Project.DM_Violations(J);
                            If Violation = Nil Then Continue;
                            LevelText := 'Other';
                            If Violation.DM_ErrorLevel = eErrorLevelWarning Then LevelText := 'Warning';
                            If Violation.DM_ErrorLevel = eErrorLevelError Then LevelText := 'Error';
                            If Violation.DM_ErrorLevel = eErrorLevelFatal Then LevelText := 'Fatal';
                            OutLines.Add('ERC|' + LevelText + '|' + CleanField(Violation.DM_DescriptorString) + '|' + CleanField(Violation.DM_DetailString));
                        End;

                        TraceLog.Add('SAVE_DUMP');
                        TraceLog.SaveToFile('__TRACE__');
                        OutLines.SaveToFile('__DUMP__');
                    Finally
                        OutLines.Free;
                    End;

                    OutLines := TStringList.Create;
                    OutLines.Add('Complete');
                    OutLines.SaveToFile('__STATUS__');
                    OutLines.Free;
                    TraceLog.Add('DONE');
                    TraceLog.SaveToFile('__TRACE__');
                    Break;
                End;
            End;
            If Not Found Then
            Begin
                TraceLog.Add('NOT_FOUND');
                TraceLog.SaveToFile('__TRACE__');
                OutLines := TStringList.Create;
                OutLines.Add('Failed=Project not found in workspace: ' + Requested);
                OutLines.SaveToFile('__STATUS__');
                OutLines.Free;
            End;
        Except
            FailLines := TStringList.Create;
            FailLines.Add('Failed=Unhandled DelphiScript exception in ExportProject');
            FailLines.SaveToFile('__STATUS__');
            FailLines.Free;
        End;
    Finally
        Inputs.Free;
        TraceLog.Free;
    End;
End;
