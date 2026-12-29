Function CleanPcbField(S : String) : String;
Begin
    Result := StringReplace(S, '|', '/', rfReplaceAll);
    Result := StringReplace(Result, #13, ' ', rfReplaceAll);
    Result := StringReplace(Result, #10, ' ', rfReplaceAll);
End;

Function FmtNum(V : Double) : String;
Begin
    Result := StringReplace(FloatToStr(V), ',', '.', rfReplaceAll);
End;

Procedure ExportPcb;
Var
    ServerDoc : IServerDocument;
    Board : IPCB_Board;
    Iter : IPCB_BoardIterator;
    Comp : IPCB_Component;
    Track : IPCB_Track;
    Via : IPCB_Via;
    Viol : IPCB_Violation;
    Stack : IPCB_LayerStack_V7;
    LayerObj : IPCB_LayerObject_V7;
    OutLines, Inputs : TStringList;
    PcbPath, NetName, LayerName : String;
    Mm, ThickMils : Double;
    LayerCount, CopperUm, OriginXUm, OriginYUm : Integer;
    BBox : TCoordRect;
Begin
    Mm := 1 / 393700.7874;
    Inputs := TStringList.Create;
    OutLines := TStringList.Create;
    ServerDoc := Nil;
    Try
        Inputs.LoadFromFile('__INPUTS__');
        PcbPath := Inputs.Strings(0);
        ResetParameters;
        ServerDoc := Client.OpenDocument('PCB', PcbPath);
        If ServerDoc = Nil Then
        Begin
            OutLines.Add('Failed=Could not open PCB document: ' + PcbPath);
            OutLines.SaveToFile('__STATUS__');
            Exit;
        End;
        Client.ShowDocument(ServerDoc);
        Board := PCBServer.GetPCBBoardByPath(PcbPath);
        If Board = Nil Then
            Board := PCBServer.GetCurrentPCBBoard;
        If Board = Nil Then
        Begin
            OutLines.Add('Failed=Could not resolve PCB board object: ' + PcbPath);
            OutLines.SaveToFile('__STATUS__');
            Exit;
        End;
        OutLines.Add('META|PCB|' + CleanPcbField(Board.FileName));
        LayerCount := 0;
        CopperUm := 0;
        Try
            Stack := Board.LayerStack_V7;
            If Stack <> Nil Then
            Begin
                LayerObj := Stack.FirstLayer;
                While LayerObj <> Nil Do
                Begin
                    ThickMils := 0;
                    Try
                        ThickMils := LayerObj.CopperThickness / 10000.0;
                    Except
                        ThickMils := 0;
                    End;
                    If ThickMils > 0 Then
                    Begin
                        LayerCount := LayerCount + 1;
                        If LayerObj.LayerID = eTopLayer Then
                            CopperUm := Round(ThickMils * 25.4)
                        Else If CopperUm = 0 Then
                            CopperUm := Round(ThickMils * 25.4);
                    End;
                    LayerObj := Stack.NextLayer(LayerObj);
                End;
            End;
        Except
            LayerCount := 0;
        End;
        If LayerCount <= 0 Then LayerCount := 4;
        OriginXUm := Round(Board.BoardOutline.BoundingRectangle.Left * Mm * 1000);
        OriginYUm := Round(Board.BoardOutline.BoundingRectangle.Bottom * Mm * 1000);
        OutLines.Add(
            'BOARD|' +
            FmtNum((Board.BoardOutline.BoundingRectangle.Right - Board.BoardOutline.BoundingRectangle.Left) * Mm) + '|' +
            FmtNum((Board.BoardOutline.BoundingRectangle.Top - Board.BoardOutline.BoundingRectangle.Bottom) * Mm) + '|' +
            IntToStr(LayerCount)
        );
        If CopperUm > 0 Then OutLines.Add('COPPER|' + IntToStr(CopperUm));
        OutLines.Add('ORIGIN|' + IntToStr(OriginXUm) + '|' + IntToStr(OriginYUm));

        Iter := Board.BoardIterator_Create;
        Iter.AddFilter_ObjectSet(MkSet(eComponentObject));
        Iter.AddFilter_LayerSet(AllLayers);
        Iter.AddFilter_Method(eProcessAll);
        Comp := Iter.FirstPCBObject;
        While Comp <> Nil Do
        Begin
            BBox := Comp.BoundingRectangleNoNameComment;
            OutLines.Add(
                'COMP|' + CleanPcbField(Comp.Name.Text) + '|' + CleanPcbField(Comp.Pattern) + '|' +
                CleanPcbField(Layer2String(Comp.Layer)) + '|' +
                FmtNum(Comp.x * Mm) + '|' + FmtNum(Comp.y * Mm) + '|' + FmtNum(Comp.Rotation) + '|' +
                FmtNum((BBox.Right - BBox.Left) * Mm) + '|' + FmtNum((BBox.Top - BBox.Bottom) * Mm)
            );
            Comp := Iter.NextPCBObject;
        End;
        Board.BoardIterator_Destroy(Iter);

        Iter := Board.BoardIterator_Create;
        Iter.AddFilter_ObjectSet(MkSet(eTrackObject));
        Iter.AddFilter_LayerSet(AllLayers);
        Iter.AddFilter_Method(eProcessAll);
        Track := Iter.FirstPCBObject;
        While Track <> Nil Do
        Begin
            LayerName := Layer2String(Track.Layer);
            If (Track.Net <> Nil) And ((Track.Layer = eTopLayer) Or (Track.Layer = eBottomLayer) Or (Pos('Mid-Layer', LayerName) > 0) Or (Pos('Internal', LayerName) > 0)) Then
                OutLines.Add(
                    'TRACK|' + CleanPcbField(Track.Net.Name) + '|' + CleanPcbField(LayerName) + '|' +
                    FmtNum(Track.x1 * Mm) + '|' + FmtNum(Track.y1 * Mm) + '|' +
                    FmtNum(Track.x2 * Mm) + '|' + FmtNum(Track.y2 * Mm) + '|' +
                    FmtNum(Track.Width * Mm)
                );
            Track := Iter.NextPCBObject;
        End;
        Board.BoardIterator_Destroy(Iter);

        Iter := Board.BoardIterator_Create;
        Iter.AddFilter_ObjectSet(MkSet(eViaObject));
        Iter.AddFilter_LayerSet(AllLayers);
        Iter.AddFilter_Method(eProcessAll);
        Via := Iter.FirstPCBObject;
        While Via <> Nil Do
        Begin
            If Via.Net <> Nil Then NetName := CleanPcbField(Via.Net.Name)
            Else NetName := '';
            OutLines.Add(
                'VIA|' + NetName + '|' + FmtNum(Via.x * Mm) + '|' + FmtNum(Via.y * Mm) + '|' +
                FmtNum(Via.HoleSize * Mm) + '|' + FmtNum(Via.Size * Mm)
            );
            Via := Iter.NextPCBObject;
        End;
        Board.BoardIterator_Destroy(Iter);

        Try
            Iter := Board.BoardIterator_Create;
            Iter.AddFilter_ObjectSet(MkSet(eViolationObject));
            Iter.AddFilter_LayerSet(AllLayers);
            Iter.AddFilter_Method(eProcessAll);
            Viol := Iter.FirstPCBObject;
            While Viol <> Nil Do
            Begin
                OutLines.Add('DRC|' + CleanPcbField(Viol.Name) + '|Error|' + CleanPcbField(Viol.Description));
                Viol := Iter.NextPCBObject;
            End;
            Board.BoardIterator_Destroy(Iter);
        Except
        End;

        OutLines.SaveToFile('__DUMP__');
        OutLines.Clear;
        OutLines.Add('Complete');
        OutLines.SaveToFile('__STATUS__');
    Finally
        If ServerDoc <> Nil Then
            Try Client.CloseDocument(ServerDoc); Except End;
        OutLines.Free;
        Inputs.Free;
    End;
End;
